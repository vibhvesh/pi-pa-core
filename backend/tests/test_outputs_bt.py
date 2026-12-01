import asyncio

from pacore.audio.bluetooth import BluetoothManager, parse_devices, parse_info, valid_mac
from pacore.audio.fakes import FakeSystem
from pacore.audio.outputs import OutputManager, Sink, choose, classify

import pytest

SPK = "AA:BB:CC:DD:EE:01"


def run(c):
    return asyncio.run(c)


def test_classify_real_world_sinks():
    assert classify({"name": "bluez_output.AA_BB.1", "properties": {"device.api": "bluez5"}}) == "bluetooth"
    assert classify({"name": "alsa_output.usb-C-Media.analog-stereo", "properties": {"device.bus": "usb"}}) == "usb"
    assert classify({"name": "alsa_output.platform-bcm2835_audio.stereo-fallback",
                     "properties": {"alsa.card_name": "bcm2835 Headphones"}}) == "jack"
    assert classify({"name": "alsa_output.platform-fef00700.hdmi.hdmi-stereo"}) == "hdmi"
    assert classify({"name": "alsa_output.platform-soc_sound.stereo-fallback"}) == "other"  # e.g. DAC HAT


def test_choose_priority_and_preferences():
    sinks = [Sink("h", "", "hdmi"), Sink("j", "", "jack"), Sink("b", "", "bluetooth"), Sink("u", "", "usb")]
    assert choose(sinks, "auto").name == "u"
    assert choose(sinks[:3], "auto").name == "b"           # BT beats jack when connected
    assert choose(sinks[:2], "auto").name == "j"
    assert choose(sinks, "jack").name == "j" and choose(sinks, "h").name == "h"
    assert choose(sinks[:2], "bluetooth").name == "j"      # preferred missing -> auto fallback
    assert choose([], "auto") is None


def test_output_manager_switches_and_moves_streams():
    fake = FakeSystem()
    om = OutputManager("auto", fake)
    assert run(om.apply()).startswith("alsa_output.usb")
    assert run(om.set_preference("jack")) == fake.default and "bcm2835" in fake.default
    assert fake.moves and fake.moves[-1] == ("7", fake.default)   # playing music/PTT moved
    st = om.state()
    assert st["current"]["kind"] == "jack" and {s["kind"] for s in st["sinks"]} == {"usb", "jack", "hdmi"}


def test_pactl_missing_reports_error():
    async def broken(cmd, timeout=15, input=None):
        return 127, "pactl: not installed"
    om = OutputManager("auto", broken)
    assert run(om.apply()) is None and "not installed" in om.state()["error"]


def test_parsers():
    assert parse_devices("Device AA:BB:CC:DD:EE:01 JBL Flip 5\nController x\n") == [(SPK, "JBL Flip 5")]
    i = parse_info("\tName: JBL\n\tPaired: yes\n\tConnected: no\n\tUUID: Audio Sink (0000110b-0000)\n")
    assert i["paired"] and not i["connected"] and i["audio"] and i["name"] == "JBL"
    with pytest.raises(ValueError):
        valid_mac("AA:BB; rm -rf /")


def test_bt_scan_pair_connect_remember_and_output_follows():
    fake = FakeSystem(usb=False)                         # Pi 4 with jack + HDMI only
    saved = {}
    bt = BluetoothManager(fake, get_saved=lambda: saved.get("m"), save=lambda m: saved.__setitem__("m", m))
    om = OutputManager("auto", fake)

    async def go():
        assert (await om.apply()).find("bcm2835") > 0
        devs = await bt.scan(3)
        assert devs[0]["audio"] and devs[0]["name"] == "JBL Flip 5"
        r = await bt.connect(SPK)
        assert r["connected"] and r["paired"] and saved["m"] == SPK
        assert (await om.apply()).startswith("bluez_output")   # auto: BT beats jack
        fake.speaker_power(SPK, False)                        # speaker switched off
        assert not await bt.reconnect_once()
        assert "bcm2835" in await om.apply()                  # falls back to jack
        fake.speaker_power(SPK, True)                         # back on -> auto reconnect
        assert await bt.reconnect_once()
        assert (await om.apply()).startswith("bluez_output")
        await bt.forget(SPK)
        assert saved["m"] is None
    run(go())


def test_bt_pair_failure_message():
    fake = FakeSystem()
    fake.bt_fail_pair = True
    bt = BluetoothManager(fake)

    async def go():
        await bt.scan(3)
        r = await bt.connect(SPK)
        assert not r["connected"] and "pairing" in r["error"]
    run(go())
