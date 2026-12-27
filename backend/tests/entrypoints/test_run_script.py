"""The Lambda Web Adapter startup scripts the zip package runs."""

import os
import stat
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]

SCRIPTS = {
    "run.sh": "exec python -m app.common.composition.api",
    "run_worker.sh": "exec python -m app.common.composition.worker",
}


@pytest.mark.unit
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_run_script_is_executable(name):
    """The adapter execs the script directly, so the zip must carry it as 0755."""
    script = BACKEND / name
    mode = script.stat().st_mode
    assert mode & stat.S_IXUSR
    assert mode & stat.S_IXGRP
    assert mode & stat.S_IXOTH
    assert os.access(script, os.X_OK)


@pytest.mark.unit
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_run_script_has_a_shebang(name):
    """Without an interpreter line the kernel cannot exec the script."""
    assert (BACKEND / name).read_text().splitlines()[0] == "#!/bin/sh"


@pytest.mark.unit
@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_run_script_execs_its_module(name):
    """The last command replaces the shell with the module that serves the function."""
    lines = [line.strip() for line in (BACKEND / name).read_text().splitlines() if line.strip()]
    assert lines[-1] == SCRIPTS[name]


@pytest.mark.unit
@pytest.mark.parametrize("module", ["app.common.composition.api", "app.common.composition.worker"])
def test_the_exec_target_is_runnable_as_a_module(module):
    """`python -m` needs a module file with a `__main__` guard calling `main`."""
    path = BACKEND.joinpath(*module.split(".")).with_suffix(".py")
    source = path.read_text()
    assert 'if __name__ == "__main__":\n    main()' in source


@pytest.mark.unit
def test_the_api_serves_every_domain():
    """`run.sh`'s module builds one application carrying all nine domains' routes."""
    from app.common.composition import api
    from app.main import app as root_a

    served = []
    api.main(serve=served.append)

    assert len(served) == 1
    assert served[0].openapi()["paths"] == root_a.openapi()["paths"]
