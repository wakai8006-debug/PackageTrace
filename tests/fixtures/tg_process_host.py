"""Production supervisor in an isolated workspace; no fake auth or TG traffic."""
from pathlib import Path
import sys
root=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(root/'modules/telegram-forensics/engine'),str(root/'sdk/python_runtime')]
from service_host import run
from main import factory
run(factory,'telegram.forensics',str(root/'modules/telegram-forensics/ui'))
