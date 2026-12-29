import csv
from pathlib import Path
root=Path(__file__).resolve().parent
out=[]
for src in sorted(root.glob('acZ_??????.csv')):
 with src.open() as f: rows=list(csv.DictReader(f))
 frames=[i for i,q in enumerate(rows) if int(q['state'])==1]
 if not frames: continue
 i,j=frames[0],frames[-1]
 before,moving,after=rows[i-1],rows[i],rows[j+1]
 assert before['state']==after['state']=='0' and int(moving['pos'])==int(before['pos'])-1
 out.append((src.name,before['pos'],moving['pos'],len(frames),before['ms'],moving['ms'],after['ms'],int(moving['ms'])-int(before['ms']),moving['raw_pA'],rows[-1]['state'],rows[-1]['z']))
with (root/'motor_timing.csv').open('w',newline='') as f:
 w=csv.writer(f);w.writerow('file before_pos after_pos moving_frames preceding_ms first_moving_ms idle_ms first_gap_ms first_moving_raw_pA final_state final_z'.split());w.writerows(out)
print(*out,sep='\n')
