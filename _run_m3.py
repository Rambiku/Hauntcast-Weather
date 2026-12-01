import os, sys, subprocess
os.chdir(r"c:\Huntercast Weather")
venv_py = r".\.venv\Scripts\python.exe"
env = {**os.environ, "PYTHONUTF8": "1", "SECRET_KEY": "dummy",
       "SUPABASE_URL": "", "SUPABASE_KEY": "", "DEBUG": "True"}

for suite in ("tests/test_m3a_providers.py", "tests/test_m3b_providers.py"):
    r = subprocess.run([venv_py, "-m", "pytest", suite, "-v", "--tb=short"],
                       capture_output=True, text=True, env=env)
    lines = (r.stdout + r.stderr).splitlines()
    print(f"\n{'='*60}\n{suite}")
    for l in lines:
        if any(x in l for x in ("PASSED", "FAILED", "ERROR", "passed", "failed", "error")):
            print(l)
    if r.returncode != 0:
        print("  FAILURES:")
        for l in lines:
            if "FAILED" in l or "AssertionError" in l:
                print(" ", l)

r = subprocess.run([venv_py, "manage.py", "check"],
                   capture_output=True, text=True, env=env)
print(f"\n{'='*60}\nmanage.py check:", r.stdout.strip() or r.stderr.strip())
