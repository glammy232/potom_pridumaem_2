import subprocess
from pathlib import Path
p=Path(__file__).parent
with (p/"progress.log").open("w") as log:
 r=subprocess.run(['/opt/payments/releases/annual-bfs-20261218-081418/.venv/bin/python',"-u",str(p/"runner.py")],stdout=log,stderr=subprocess.STDOUT)
(p/"exit-code.txt").write_text(str(r.returncode))
