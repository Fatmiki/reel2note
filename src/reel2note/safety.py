import os
import signal
import subprocess


def run_worker(command, timeout, directory):
    with (directory / "worker.log").open("w+") as log:
        with subprocess.Popen(command, start_new_session=True, stdout=log,
                              stderr=subprocess.STDOUT) as child:
            try:
                status = child.wait(timeout=timeout)
            except BaseException as error:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait()
                if isinstance(error, subprocess.TimeoutExpired):
                    raise TimeoutError(f"link exceeded {timeout:g}s timeout") from None
                raise
        if status:
            log.seek(0)
            lines = log.read().splitlines()
            raise RuntimeError(lines[-1] if lines else f"worker exited with status {status}")
