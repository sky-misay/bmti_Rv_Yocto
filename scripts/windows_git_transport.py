#!/usr/bin/env python3
"""Use Windows Git for bare repositories on SMB, avoiding DrvFS chmod failures."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

if len(sys.argv) != 3 or sys.argv[1] not in ('upload-pack', 'receive-pack'):
    raise SystemExit('Expected upload-pack|receive-pack and one local SMB repository path')
executable = os.environ.get('C930_WINDOWS_GIT') or shutil.which('git.exe') or shutil.which('git.exe', path=str(Path.home() / '.local/bin'))
if not executable:
    raise SystemExit('Windows Git is required for windows-smb transport; set C930_WINDOWS_GIT or use a NAS SSH URL')
if sys.argv[2].startswith('//'):
    path = sys.argv[2].replace('/', '\\')
elif sys.argv[2].startswith('\\\\'):
    path = sys.argv[2]
else:
    path = subprocess.check_output(['wslpath', '-w', sys.argv[2]], text=True).strip()
if not path.startswith('\\\\') or path.lower().startswith(('\\\\wsl.localhost\\', '\\\\wsl$\\')):
    raise SystemExit('windows-smb expects //server/share/repo.git or its mounted path')
safe = path.replace('\\', '/')
raise SystemExit(subprocess.run([executable, '-c', 'safe.directory=' + safe, sys.argv[1], path]).returncode)
