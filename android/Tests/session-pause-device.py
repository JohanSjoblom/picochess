#!/usr/bin/env python3
"""Real Android Home/return and optional display sleep, without resetting a game."""
import argparse
import asyncio
import hashlib
import json
import time
from urllib.request import Request, urlopen
from tornado.websocket import websocket_connect
from android_regression import Device, PKG


async def run(device, wait_seconds, standby):
    ui_forward, wsurl = device.forward()
    ws=None
    core_forward=None
    try:
        ws=await websocket_connect(wsurl,connect_timeout=8)
        seq=0
        async def cdp(method,**params):
            nonlocal seq
            seq+=1
            await ws.write_message(json.dumps({"id":seq,"method":method,"params":params}))
            while raw:=await asyncio.wait_for(ws.read_message(),12):
                msg=json.loads(raw)
                if msg.get("id")==seq:
                    if "error" in msg:raise RuntimeError("WebView DevTools request failed")
                    return msg["result"]
            raise RuntimeError("WebView connection closed")
        addr=(await cdp("Runtime.evaluate",expression="location.origin",returnByValue=True))["result"]["value"]
        port=int(addr.rsplit(":",1)[1])
        jars=await cdp("Network.getCookies",urls=[addr+"/"])
        session=next(c["value"] for c in jars["cookies"] if c.get("name")=="pico_session")
        saved=json.loads(device.adb("shell",f"run-as {PKG} cat files/pico-core/ready.json"))
        assert saved["port"]==port
        assert saved["session"]==hashlib.sha256(session.encode("ascii")).hexdigest()
        core_forward=device.adb("forward","tcp:0","tcp:"+str(port))
        url="http://127.0.0.1:"+core_forward+"/android/session"
        def state():
            req=Request(url,headers={"Cookie":"pico_session="+session,"Host":"127.0.0.1:"+str(port)})
            with urlopen(req,timeout=5) as reply:
                return json.load(reply)
        def pids():
            return tuple(device.adb("shell",f"pidof {name} || true") for name in (PKG,PKG+":core",PKG+":retro"))
        def link():
            for kind in ("chessnut-evo","chessnut","dgt","millennium","certabo"):
                raw=device.adb("shell",f"run-as {PKG} cat files/{kind}-bridge/board.json 2>/dev/null || true")
                if raw:
                    row=json.loads(raw)
                    if row.get("enabled"):
                        return kind,row.get("mode"),row.get("link")
            return None
        async def until(predicate,seconds=25):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                current=state()
                if predicate(current):return current
                await asyncio.sleep(.2)
            raise RuntimeError("PicoChess session did not reach expected lifecycle state")
        before=state()
        assert not before["paused"],"Start with a visible, unpaused game."
        identity=pids()
        assert all(identity[:2]),identity
        board=link()
        print(device.model,device.version,"PID",identity,"board",board,"moves",before["moves"],flush=True)
        actions=[("Home","KEYCODE_HOME")]
        if standby:actions.append(("Standby","KEYCODE_SLEEP"))
        for label,key in actions:
            before=state()
            device.adb("shell","input","keyevent",key)
            paused=await until(lambda s:s["paused"] and s["ready"] and not s["clock_running"])
            assert pids()==identity, "A session process restarted"
            assert before["fen"]==paused["fen"] and before["moves"]==paused["moves"], "Position changed on switch"
            await asyncio.sleep(wait_seconds)
            frozen=state()
            assert frozen["seconds"]==paused["seconds"] and frozen["fen"]==paused["fen"], "Game changed while suspended"
            assert pids()==identity
            if board and board[1]=="connected":
                assert link()==board,"Native board link changed while paused"
            if key=="KEYCODE_SLEEP":
                device.adb("shell","input","keyevent","KEYCODE_WAKEUP")
            device.adb("shell","am","start","-n",PKG+"/.MainActivity")
            resumed=await until(lambda s:not s["paused"])
            assert resumed["fen"]==paused["fen"] and resumed["moves"]==paused["moves"]
            assert pids()==identity
            if before["clock_running"]:
                assert resumed["clock_running"],"Running clock not restored"
            if board and board[1]=="connected":
                assert link()==board,"Native board link changed on resume"
            print("PASS",label,"same processes, FEN and history; clock frozen during background",flush=True)
        print("Manual follow-up: make a legal move on the physical board and verify the actual artwork and LEDs.",flush=True)
    finally:
        if ws:ws.close()
        if core_forward:device.adb("forward","--remove","tcp:"+core_forward)
        device.adb("forward","--remove","tcp:"+ui_forward)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--device",required=True)
    p.add_argument("--confirm-session-test",action="store_true",help="Allow temporarily switching the running app.")
    p.add_argument("--standby",action="store_true",help="Also put the screen to sleep; manually unlock if needed.")
    p.add_argument("--wait",type=float,default=5)
    a=p.parse_args()
    if not a.confirm_session_test:p.error("Confirm the test on the selected device.")
    if not 1<=a.wait<=180:p.error("Wait must be between 1 and 180 seconds.")
    asyncio.run(run(Device(a.device),a.wait,a.standby))
