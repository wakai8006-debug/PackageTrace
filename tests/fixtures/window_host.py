"""Real API/WGC transport with ADB disabled. Never touches a phone."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'modules/mobile-forensics/engine'),str(ROOT/'sdk/python_runtime')]
import main
from mobile import Engine
from service_host import run
class NoAdb:
    binary='test-no-adb'
    def devices(self,**kwargs):return []
    def require(self,serial):raise ValueError('真实手机在测试中禁用')
    def close(self):pass
main.Engine=lambda root:Engine(root,NoAdb())
run(main.factory,'mobile.forensics',str(ROOT/'modules/mobile-forensics/ui'))
