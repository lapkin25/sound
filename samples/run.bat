python ../run_sound/run_pr_v01.py %1.pr
python ../run_sound/pr2sound_v01.py %1.pr -o %1.sound.json
python ../run_sound/run_sound.py %1.sound.json