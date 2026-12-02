"""Xiaomi cloud connector: login, device list, MIoT properties and map files.

The login flow (credentials, captcha, e-mail 2FA, QR code) is adapted from
PiotrMachowski/Home-Assistant-custom-components-Xiaomi-Cloud-Map-Extractor
(MIT licence, (c) Piotr Machowski). What is different here: nothing ever
talks to the vacuum on the LAN. The map's object name and the robot status
are read from the cloud too, so no IP address or token is needed.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, asdict
from typing import Any
from urllib.parse import parse_qs, urlparse

from aiohttp import ClientSession, ClientTimeout
from yarl import URL

from .crypto import (
    decrypt_rc4,
    generate_agent,
    generate_device_id,
    generate_enc_params,
    generate_nonce,
    signed_nonce,
    to_json,
)
from .exceptions import (
    CaptchaRequired,
    FailedConnectionError,
    FailedLoginError,
    InvalidCredentialsError,
    TwoFactorRequired,
)

_LOGGER = logging.getLogger(__name__)

SERVERS = ["de", "cn", "us", "ru", "tw", "sg", "in", "i2"]
_TIMEOUT = ClientTimeout(total=20)


@dataclass
class CloudDevice:
    did: str
    name: str
    model: str
    server: str
    owner_id: int
    spec_type: str = ""
    mac: str | None = None


@dataclass
class CloudSession:
    """Everything needed to resume a logged-in session without logging in again."""

    server: str
    user_id: str
    c_user_id: str | None
    service_token: str
    ssecurity: str
    expiration: str | None  # ISO time
    device_id: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> CloudSession:
        return cls(**{k: d.get(k) for k in cls.__dataclass_fields__})


class XiaomiCloud:
    def __init__(self, session_factory: Callable[[], ClientSession], server: str = "de") -> None:
        self._factory = session_factory
        self.server = server
        self.device_id = generate_device_id()
        self._http: ClientSession | None = None
        self._headers: dict[str, str] = {}
        self._username: str | None = None
        self._password: str | None = None
        self._sign: str | None = None
        self._lp_url: str | None = None
        self.user_id: str | None = None
        self.c_user_id: str | None = None
        self.service_token: str | None = None
        self.ssecurity: str | None = None
        self.expiration: dt.datetime | None = None
        tz = dt.datetime.now().astimezone().strftime("%z") or "+0000"
        self._timezone = f"GMT{tz[:-2]}:{tz[-2:]}"
        self._locale = "en_GB"

    # ------------------------------------------------------------------ session

    def _new_http(self) -> None:
        self._http = self._factory()
        cookies = {"sdkVerdion": "accountsdk-18.8.15", "deviceId": self.device_id}
        self._http.cookie_jar.update_cookies(cookies, response_url=URL("https://mi.com"))
        self._http.cookie_jar.update_cookies(cookies, response_url=URL("https://xiaomi.com"))
        self._headers = {"User-Agent": generate_agent(), "Content-Type": "application/x-www-form-urlencoded"}

    async def _get(self, url, **kw):
        headers = {**kw.pop("headers", {}), **self._headers}
        return await self._http.get(url, headers=headers, timeout=kw.pop("timeout", _TIMEOUT), **kw)

    async def _post(self, url, **kw):
        headers = {**kw.pop("headers", {}), **self._headers}
        return await self._http.post(url, headers=headers, timeout=kw.pop("timeout", _TIMEOUT), **kw)

    @property
    def authenticated(self) -> bool:
        if not self.service_token or not self.ssecurity:
            return False
        return self.expiration is None or self.expiration > dt.datetime.now() + dt.timedelta(hours=6)

    def export(self) -> CloudSession:
        return CloudSession(
            server=self.server,
            user_id=str(self.user_id),
            c_user_id=self.c_user_id,
            service_token=self.service_token or "",
            ssecurity=self.ssecurity or "",
            expiration=self.expiration.isoformat() if self.expiration else None,
            device_id=self.device_id,
        )

    @classmethod
    def restore(cls, data: CloudSession, session_factory, username=None, password=None) -> XiaomiCloud:
        c = cls(session_factory, data.server)
        c.device_id = data.device_id or c.device_id
        c._new_http()
        c.user_id, c.c_user_id = data.user_id, data.c_user_id
        c.service_token, c.ssecurity = data.service_token, data.ssecurity
        c.expiration = dt.datetime.fromisoformat(data.expiration) if data.expiration else None
        c._username, c._password = username, password
        c._apply_cookies()
        return c

    def _apply_cookies(self) -> None:
        cookies = {
            k: str(v)
            for k, v in {
                "serviceToken": self.service_token,
                "yetAnotherServiceToken": self.service_token,
                "userId": self.user_id,
                "cUserId": self.c_user_id,
            }.items()
            if v
        }
        for domain in ("https://account.xiaomi.com", "https://api.io.mi.com", "https://sts.api.io.mi.com"):
            self._http.cookie_jar.update_cookies(cookies, URL(domain))

    # ------------------------------------------------------------------ login: credentials

    async def login(self, username: str, password: str) -> None:
        """Log in. Raises CaptchaRequired / TwoFactorRequired when Xiaomi asks for more."""
        self._username, self._password = username, password
        self._new_http()
        sign = await self._step1()
        location = sign if sign.startswith("http") else await self._step2(sign)
        await self._step3(location)

    async def relogin(self) -> bool:
        """Silent login with stored credentials (no 2FA possible). True on success."""
        if not self._username or not self._password:
            return False
        try:
            await self.login(self._username, self._password)
            return True
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Silent re-login failed: %s", err)
            return False

    async def _step1(self) -> str:
        url = "https://account.xiaomi.com/pass/serviceLogin?sid=xiaomiio&_json=true"
        try:
            r = await self._get(url, cookies={"userId": self._username})
            j = to_json(await r.text())
        except Exception as err:
            raise FailedLoginError() from err
        return j["_sign"] if r.status == 200 and "_sign" in j else ""

    async def _step2(self, sign: str, captcha: str | None = None) -> str:
        url = "https://account.xiaomi.com/pass/serviceLoginAuth2"
        params = {
            "sid": "xiaomiio",
            "hash": hashlib.md5(self._password.encode()).hexdigest().upper(),
            "callback": "https://sts.api.io.mi.com/sts",
            "qs": "%3Fsid%3Dxiaomiio%26_json%3Dtrue",
            "user": self._username,
            "_sign": sign,
            "_json": "true",
        }
        if captcha:
            params["captCode"] = captcha
        try:
            r = await self._post(url, params=params)
            j = to_json(await r.text())
        except Exception as err:
            raise InvalidCredentialsError() from err
        if r.status == 200:
            if "ssecurity" in j:
                self.ssecurity = j["ssecurity"]
                self.user_id = str(j["userId"])
                self.c_user_id = j.get("cUserId")
                self.expiration = dt.datetime.now() + dt.timedelta(seconds=self._max_age(r))
                return j["location"]
            if (nurl := j.get("notificationUrl")) is not None:
                await self._start_two_factor(nurl)
            if (curl := j.get("captchaUrl")) is not None:
                self._sign = sign
                if curl.startswith("/"):
                    curl = "https://account.xiaomi.com" + curl
                img = await (await self._get(curl)).read()
                raise CaptchaRequired(curl, img)
        raise InvalidCredentialsError()

    @staticmethod
    def _max_age(resp) -> int:
        try:
            return int(resp.cookies.get("userId").get("max-age"))
        except Exception:  # noqa: BLE001
            return 20 * 24 * 3600

    async def _step3(self, location: str) -> None:
        try:
            r = await self._get(location)
            await r.text()
        except Exception as err:
            raise InvalidCredentialsError() from err
        if r.status == 200 and "serviceToken" in r.cookies:
            self.service_token = r.cookies.get("serviceToken").value
        else:
            raise InvalidCredentialsError()

    async def continue_with_captcha(self, code: str) -> None:
        location = await self._step2(self._sign, code)
        await self._step3(location)

    # ------------------------------------------------------------------ login: e-mail code (2FA)

    async def _start_two_factor(self, notification_url: str) -> None:
        headers = {"User-Agent": generate_agent(), "Content-Type": "application/x-www-form-urlencoded"}
        await self._get(notification_url, headers=headers)
        context = parse_qs(urlparse(notification_url).query)["context"][0]
        await self._get(
            "https://account.xiaomi.com/identity/list",
            params={"sid": "xiaomiio", "context": context, "_locale": "en_US"},
            headers=headers,
        )
        await self._post(
            "https://account.xiaomi.com/identity/auth/sendEmailTicket",
            params={"_dc": str(int(time.time() * 1000)), "sid": "xiaomiio", "context": context, "mask": "0", "_locale": "en_US"},
            data={"retry": "0", "icode": "", "_json": "true", "ick": ""},
            headers=headers,
        )
        raise TwoFactorRequired(url=notification_url, headers=headers, context=context)

    def _cookie(self, name: str, *urls: str) -> str | None:
        for u in urls:
            c = self._http.cookie_jar.filter_cookies(URL(u)).get(name)
            if c:
                return c.value
        return None

    async def continue_with_two_factor(self, code: str, pending: TwoFactorRequired) -> None:
        headers = dict(pending.headers)
        headers.setdefault("Referer", "https://account.xiaomi.com/identity/auth/sendEmailTicket")
        headers.setdefault("Origin", "https://account.xiaomi.com")
        ick = self._cookie("ick", "https://account.xiaomi.com") or ""
        r = await self._post(
            "https://account.xiaomi.com/identity/auth/verifyEmail",
            params={"_flag": "8", "_json": "true", "sid": "xiaomiio", "context": pending.context, "mask": "0", "_locale": "en_US"},
            data={"_flag": "8", "ticket": code, "trust": "false", "_json": "true", "ick": ick},
            headers=headers,
        )
        if r.status != 200:
            raise FailedLoginError("verifyEmail failed")
        finish = None
        text = await r.text()
        try:
            finish = to_json(text).get("location")
        except Exception:  # noqa: BLE001
            finish = r.headers.get("Location")
            if not finish and (m := re.search(r'https://account\.xiaomi\.com/identity/result/check\?[^"\']+', text)):
                finish = m.group(0)
        if not finish:
            r0 = await self._get(
                "https://account.xiaomi.com/identity/result/check",
                params={"sid": "xiaomiio", "context": pending.context, "_locale": "en_US"},
                headers=headers,
                allow_redirects=False,
            )
            if r0.status in (301, 302) and r0.headers.get("Location"):
                finish = str(r0.url) if "serviceLoginAuth2/end" in str(r0.url) else r0.headers["Location"]
        if not finish:
            raise FailedLoginError("2FA: no finish location")
        if "identity/result/check" in finish:
            r = await self._get(finish, headers=headers, allow_redirects=False)
            end_url = r.headers.get("Location")
        else:
            end_url = finish
        if not end_url:
            raise FailedLoginError("2FA: no Auth2/end url")
        r = await self._get(end_url, headers=headers, allow_redirects=False)
        body = await r.text()
        if r.status == 200 and "Xiaomi Account - Tips" in body:
            r = await self._get(end_url, headers=headers, allow_redirects=False)
            body = await r.text()
        if prag := r.headers.get("extension-pragma"):
            try:
                self.ssecurity = json.loads(prag).get("ssecurity") or self.ssecurity
            except ValueError:
                pass
        if not self.ssecurity:
            raise FailedLoginError("2FA: ssecurity missing")
        sts = r.headers.get("Location")
        if not sts and (i := body.find("https://sts.api.io.mi.com/sts")) != -1:
            j = body.find('"', i)
            sts = body[i : (j if j != -1 else i + 300)]
        if not sts:
            raise FailedLoginError("2FA: no STS redirect")
        r = await self._get(sts, headers=headers, allow_redirects=True)
        if r.status != 200:
            raise FailedLoginError("2FA: STS failed")
        self.service_token = self._cookie("serviceToken", str(r.url), "https://sts.api.io.mi.com")
        if not self.service_token:
            raise FailedLoginError("2FA: serviceToken missing")
        self.user_id = self._cookie("userId", "https://account.xiaomi.com", "https://sts.api.io.mi.com") or self.user_id
        self.c_user_id = self._cookie("cUserId", "https://account.xiaomi.com", "https://sts.api.io.mi.com") or self.c_user_id
        self.expiration = dt.datetime.now() + dt.timedelta(days=20)

    # ------------------------------------------------------------------ login: QR code

    async def qr_start(self) -> tuple[bytes, str]:
        """Returns (qr_png_bytes, login_link). Then await qr_wait()."""
        self._new_http()
        r = await self._get("https://account.xiaomi.com/pass/serviceLogin?sid=xiaomiio&_json=true")
        if r.status != 200:
            raise FailedLoginError("QR step 1")
        j = to_json(await r.text())
        loc = dict(URL(j["location"]).query)
        data = {
            "_qrsize": "480", "qs": j["qs"], "bizDeviceType": "", "callback": j["callback"], "_json": "true",
            "theme": "", "sid": "xiaomiio", "needTheme": "false", "showActiveX": "false",
            "serviceParam": loc["serviceParam"], "_local": "en_GB", "_sign": j["_sign"],
            "_dc": str(int(time.time() * 1000)),
        }
        r = await self._get(URL("https://account.xiaomi.com/longPolling/loginUrl").with_query(data))
        j = to_json(await r.text())
        if r.status != 200 or j.get("code") != 0:
            raise FailedLoginError("QR code unavailable")
        img = await (await self._get(j["qr"])).read()
        self._lp_url = j["lp"]
        return img, j["loginUrl"]

    async def qr_wait(self) -> None:
        try:
            r = await self._get(self._lp_url, timeout=ClientTimeout(total=120), headers={"Connection": "keep-alive"})
        except asyncio.TimeoutError as err:
            raise FailedLoginError("QR timeout") from err
        j = to_json(await r.text())
        if r.status != 200 or j.get("code") != 0:
            raise FailedLoginError("QR polling failed")
        max_age = self._max_age(r)
        r2 = await self._get(j["location"])
        if r2.status != 200:
            raise FailedLoginError("QR final jump failed")
        self.user_id = str(j["userId"])
        self.ssecurity = j["ssecurity"]
        self.c_user_id = j.get("cUserId")
        self.service_token = r2.cookies.get("serviceToken").value
        self.expiration = dt.datetime.now() + dt.timedelta(seconds=max_age)

    # ------------------------------------------------------------------ API

    def api_url(self, server: str | None = None) -> str:
        server = server or self.server
        return "https://" + ("" if server == "cn" else server + ".") + "api.io.mi.com/app"

    async def call(self, path: str, data: dict | list, server: str | None = None) -> Any:
        """Encrypted (RC4) MIoT app API call. `path` like '/v2/home/rpc/123'."""
        url = self.api_url(server) + path
        params = {"data": json.dumps(data, separators=(",", ":"))}
        cookies = {
            k: str(v)
            for k, v in {
                "userId": self.user_id,
                "cUserId": self.c_user_id,
                "yetAnotherServiceToken": self.service_token,
                "serviceToken": self.service_token,
                "locale": self._locale,
                "timezone": self._timezone,
                "is_daylight": time.daylight,
                "dst_offset": time.localtime().tm_isdst * 3600 * 1000,
                "channel": "MI_APP_STORE",
            }.items()
            if v is not None
        }
        headers = {
            "Accept-Encoding": "identity",
            "x-xiaomi-protocal-flag-cli": "PROTOCAL-HTTP2",
            "MIOT-ENCRYPT-ALGORITHM": "ENCRYPT-RC4",
        }
        nonce = generate_nonce(round(time.time() * 1000))
        s_nonce = signed_nonce(self.ssecurity, nonce)
        fields = generate_enc_params(url, "POST", s_nonce, nonce, params, self.ssecurity)
        try:
            r = await self._post(url, headers=headers, cookies=cookies, params=fields)
            text = await r.text()
        except Exception as err:
            raise FailedConnectionError(str(err)) from err
        if r.status in (401, 403):
            raise FailedLoginError(f"HTTP {r.status}")
        if r.status != 200:
            raise FailedConnectionError(f"HTTP {r.status}")
        try:
            return json.loads(decrypt_rc4(signed_nonce(self.ssecurity, fields["_nonce"]), text))
        except Exception as err:  # noqa: BLE001
            # Expired sessions sometimes answer 200 with a plain JSON error.
            try:
                j = json.loads(text)
                if j.get("code") in (2, 3, -6):
                    raise FailedLoginError(j.get("message", "auth")) from err
            except ValueError:
                pass
            raise FailedConnectionError("undecodable response") from err

    async def get_devices(self, server: str | None = None) -> list[CloudDevice]:
        servers = [server] if server else SERVERS
        lists = await asyncio.gather(*(self._devices_on(s) for s in servers), return_exceptions=True)
        out: list[CloudDevice] = []
        for lst in lists:
            if isinstance(lst, FailedLoginError):
                raise lst
            if isinstance(lst, list):
                out.extend(lst)
        return out

    async def _devices_on(self, server: str) -> list[CloudDevice]:
        try:
            homes = await self.call(
                "/v2/homeroom/gethome",
                {"fg": True, "fetch_share": True, "fetch_share_dev": True, "limit": 300, "app_ver": 7},
                server,
            )
        except FailedConnectionError:
            return []
        res = (homes or {}).get("result") or {}
        found = [(int(h["id"]), h["uid"]) for h in (res.get("homelist") or []) + (res.get("share_home_list") or [])]
        out: list[CloudDevice] = []
        for home_id, owner in found:
            try:
                r = await self.call(
                    "/v2/home/home_device_list",
                    {"home_id": home_id, "home_owner": owner, "limit": 200, "get_split_device": True, "support_smart_home": True},
                    server,
                )
            except FailedConnectionError:
                continue
            for d in ((r or {}).get("result") or {}).get("device_info") or []:
                out.append(
                    CloudDevice(
                        did=str(d["did"]), name=d.get("name", d["did"]), model=d.get("model", ""),
                        server=server, owner_id=int(owner), spec_type=d.get("spec_type", ""), mac=d.get("mac"),
                    )
                )
        # The same device can be listed in several homes.
        uniq = {d.did: d for d in out}
        return list(uniq.values())

    async def rpc(self, did: str, method: str, params: Any = None) -> Any:
        """A miio command through the cloud (Roborock robots on a Xiaomi Home account)."""
        r = await self.call(f"/home/rpc/{did}", {"id": 1, "method": method, "params": params if params is not None else []})
        return (r or {}).get("result")

    async def get_home_rooms(self) -> dict[str, str]:
        """Room id -> name for every room in the account's Xiaomi Home homes."""
        r = await self.call("/v2/homeroom/gethome", {"fg": True, "fetch_share": True, "fetch_share_dev": True, "limit": 300, "app_ver": 7})
        res = (r or {}).get("result") or {}
        out: dict[str, str] = {}
        for home in (res.get("homelist") or []) + (res.get("share_home_list") or []):
            for room in home.get("roomlist") or []:
                if room.get("id") and room.get("name"):
                    out[str(room["id"])] = str(room["name"])
        return out

    async def get_roborock_map_url(self, obj_name: str) -> str | None:
        r = await self.call("/home/getmapfileurl", {"obj_name": obj_name})
        return ((r or {}).get("result") or {}).get("url")

    async def get_props(self, did: str, props: list[tuple[int, int]]) -> dict[tuple[int, int], Any]:
        """Reads MIoT properties through the cloud (no LAN access)."""
        r = await self.call("/miotspec/prop/get", {"params": [{"did": did, "siid": s, "piid": p} for s, p in props]})
        out: dict[tuple[int, int], Any] = {}
        for item in (r or {}).get("result") or []:
            if item.get("code", 0) == 0 and "value" in item:
                out[(int(item["siid"]), int(item["piid"]))] = item["value"]
        return out

    async def set_props(self, did: str, props: list[tuple[int, int, Any]]) -> Any:
        """Writes MIoT properties through the cloud."""
        r = await self.call("/miotspec/prop/set", {"params": [{"did": did, "siid": s, "piid": p, "value": v} for s, p, v in props]})
        return (r or {}).get("result")

    async def action(self, did: str, siid: int, aiid: int, params: list[dict]) -> Any:
        """Runs a MIoT action through the cloud; params are [{"piid": n, "value": v}, ...]."""
        r = await self.call(f"/v2/home/rpc/{did}", {"method": "action", "params": {"did": did, "siid": siid, "aiid": aiid, "in": params}})
        return (r or {}).get("result")

    async def get_file_url(self, obj_name: str) -> str | None:
        """Signed download URL for a cloud object such as '<uid>/<did>/0'."""
        for path in ("/v2/home/get_interim_file_url", "/v2/home/get_interim_file_url_pro"):
            try:
                r = await self.call(path, {"obj_name": obj_name})
            except FailedConnectionError:
                continue
            url = ((r or {}).get("result") or {}).get("url")
            if url:
                return url
        return None

    async def download(self, url: str) -> bytes:
        try:
            r = await self._http.get(url, timeout=_TIMEOUT)
            if r.status != 200:
                raise FailedConnectionError(f"map download HTTP {r.status}")
            return await r.read()
        except FailedConnectionError:
            raise
        except Exception as err:
            raise FailedConnectionError(str(err)) from err
