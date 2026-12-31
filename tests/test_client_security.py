# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise the clients against a loopback server with no real credentials."""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, Mock, patch

try:
    import homeassistant
except ModuleNotFoundError:
    homeassistant = None
else:
    import aiohttp
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from custom_components.kaadas import (
        PLATFORMS, api, binary_sensor, const, coordinator, login_client, miniapp_client, sensor, websocket,
    )


@unittest.skipIf(homeassistant is None, "Requires Home Assistant")
class TestClientSecurity(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.status = 307

        async def handle(request):
            self.requests.append(request.path)
            if request.path == "/destination":
                return web.json_response({"code": 200})
            if request.path == "/socket":
                ws = web.WebSocketResponse()
                await ws.prepare(request)
                await ws.close()
                return ws
            return web.Response(status=self.status, headers={"Location": "/destination"})

        app = web.Application()
        app.router.add_route("*", "/{path:.*}", handle)
        server = await self.enterAsyncContext(TestServer(app))
        self.base = str(server.make_url("/")).rstrip("/")
        self.session = await self.enterAsyncContext(aiohttp.ClientSession())
        self.login = login_client.KaadasClient(account="test", password="test")
        self.addAsyncCleanup(self.login.close)
        self.client = api.KaadasApi(None, "test", "device", "test", "test", "test")

    async def test_lock_status_is_sensor_only(self):
        self.assertEqual(set(PLATFORMS), {"sensor", "binary_sensor"})
        entry = Mock(entry_id="front", data={}, options={})
        events = Mock()
        hass = Mock(data={const.DOMAIN: {"front": {"lock_event": events}}})
        entities = []
        await binary_sensor.async_setup_entry(hass, entry, entities.extend)
        overall, = entities
        self.assertEqual(overall.unique_id, "front_overall")
        self.assertEqual(overall.device_class, "lock")
        self.assertFalse(hasattr(overall, "async_unlock"))
        self.assertFalse(hasattr(overall, "async_lock"))
        for value in (None, True, False):
            events.state.engine.data = {"unlocked": value}
            self.assertIs(overall.is_on, value)

    def test_exact_cloud_endpoints(self):
        self.assertEqual(const.API_BASE_URL, "https://app.kaadas.com:34000")
        self.assertEqual(const.MINIAPP_BASE_URL + const.MINIAPP_LOGIN_ENDPOINT,
                         "https://miniapp-cn.kaadas.com/user/login")
        self.assertEqual(const.WS_URL, "wss://miniws-cn.kaadas.com/ws/api/")

    async def test_unlisted_paths_rejected_before_network(self):
        with patch.object(api, "async_get_clientsession") as get_session, \
             patch.object(self.login, "_get_session") as login_session:
            for path in ("/unknown", "https://example.invalid/", "//example.invalid/test"):
                with self.assertRaises(api.UpdateFailed):
                    await self.client.async_post(path, {}, "1")
                with self.assertRaises(login_client.ProtocolError):
                    await self.login._request_json("GET", path)
            get_session.assert_not_called()
            login_session.assert_not_called()

    async def test_http_clients_stop_at_first_response(self):
        with (
            patch.object(api, "API_BASE_URL", self.base),
            patch.object(api, "async_get_clientsession", return_value=self.session),
            patch.object(login_client, "API_BASE_URL", self.base),
            patch.object(miniapp_client, "MINIAPP_BASE_URL", self.base),
        ):
            for status in (301, 302, 303, 307, 308):
                self.status = status
                self.requests.clear()
                with self.assertRaises(api.UpdateFailed):
                    await self.client.async_post(const.DEVICE_INFO_ENDPOINT, {}, "1")
                with self.assertRaises(login_client.ProtocolError):
                    await self.login._request_json("POST", "/app/user/login/getuserbytel")
                with self.assertRaises(login_client.ProtocolError):
                    await self.login.fetch_captcha()
                with self.assertRaises(miniapp_client.MiniAppLoginError):
                    await miniapp_client.async_exchange_miniapp_token(self.session, "test", "test")
                self.assertEqual(self.requests, [
                    const.DEVICE_INFO_ENDPOINT, "/app/user/login/getuserbytel",
                    "/app/user/login/graphicalCode", "/user/login",
                ])

    async def test_websocket_rejects_redirect_but_accepts_upgrade(self):
        url = self.base.replace("http:", "ws:")
        async with websocket._ws_session() as session:
            for status in (301, 302, 303, 307, 308):
                self.status = status
                self.requests.clear()
                with self.assertRaisesRegex(aiohttp.ClientConnectionError, "redirect blocked"):
                    await session.ws_connect(url + "/redirect")
                self.assertEqual(self.requests, ["/redirect"])
            async with session.ws_connect(url + "/socket") as ws:
                self.assertEqual((await ws.receive()).type, aiohttp.WSMsgType.CLOSE)

    async def test_doorbell_discards_photo_and_retains_text(self):
        event = {"eventId": "event", "time": "now", "textContent": "doorbell",
                 "thumbUrl": self.base + "/photo", "imageUrl": self.base + "/full"}
        info = Mock()
        info._api.async_post = AsyncMock(return_value={"data": [event]})
        info.data = await coordinator.DoorbellCoordinator._async_update_data(info)
        entity = sensor.KaadasDoorbellSensor(info, Mock())
        self.assertNotIn("image", PLATFORMS)
        self.assertEqual(info.data, {"event_id": "event", "time": "now", "text_content": "doorbell"})
        self.assertEqual(entity.native_value, "doorbell")
        self.assertEqual(entity.extra_state_attributes, {"time": "now", "event_id": "event"})
        self.assertFalse(self.requests)
