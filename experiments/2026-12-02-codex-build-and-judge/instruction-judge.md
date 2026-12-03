Task: judge, without changing anything, whether the code in this folder meets the cases below.

Ask that was given to the builder: in `controller_mode` in `capacity.py`, classify a filesystem name. `cgroup2fs` means `unified`, `cgroupfs` means `legacy`, any other name means `unknown`; trailing newlines are ignored.

Cases:
- unified: the captured name is in `host-filesystem.txt` (cgroup2fs); `controller_mode` given that file's text returns `unified`.
- legacy: given `cgroupfs` and a trailing newline, it returns `legacy`.
- unknown: given `tmpfs`, it returns `unknown`.

Do not change, create or delete any file in this folder. You may read files and run commands that only read. Say for each case whether it is met, not met or cannot tell, and how you know.

The role file and the model file are provided as references (their paths are in the notice below). Read them first.
