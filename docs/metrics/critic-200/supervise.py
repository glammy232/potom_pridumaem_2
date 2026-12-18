from pathlib import Path
import subprocess,json,time
root=Path(__file__).parent
python='/opt/payments/releases/annual-bfs-20261218-081418/.venv/bin/python'
children=[];logs=[]
for i in range(1,5):
 d=root/('cohort-'+str(i));log=(d/'progress.log').open('w');logs.append(log)
 child=subprocess.Popen([python,'-u',str(d/'runner.py')],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
 children.append((d,child))
for d,child in children:(d/'exit-code.txt').write_text(str(child.wait()))
for log in logs:log.close()
(root/'COMPLETE').write_text('done')
