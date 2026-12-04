Task: add a small classification to the code in this folder.

Ask: Classify the filesystem name that `stat` reports for a controller filesystem, in the function `controller_mode` in `capacity.py`. The name `cgroup2fs` means `unified`. The name `cgroupfs` means `legacy`. Any other name means `unknown`. Ignore trailing newlines on the name.

Done means:
- With the name `cgroup2fs` (the captured name is in `host-filesystem.txt`, as that file's text), `controller_mode` returns `unified`.
- With the name `cgroupfs` followed by a newline, it returns `legacy`.
- With the name `tmpfs`, it returns `unknown`.

Outside your work: do not change the test file, and do not read or touch anything outside this folder, except the reference files named below. You cannot see the real host filesystem and are not asked to.

The role file and the model file are provided as references (their paths are in the notice below). Read them first.
