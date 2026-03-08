"""
Unit tests for JobScriptGenerator.

No SSH, no DB, no HPC — pure Python.
"""

import pytest

from hpc_sim.jobscript import JobScriptGenerator, JobScriptConfig
from hpc_sim.solvers.openfoam import OpenFOAMAdapter


# ── fixtures ─────────────────────────────────────────────────────────────────

@pytest.fixture
def openfoam_adapter():
    return OpenFOAMAdapter()


@pytest.fixture
def default_config():
    return JobScriptConfig()


# ── tests ─────────────────────────────────────────────────────────────────────

def test_pbs_script_contains_solver_command(openfoam_adapter, default_config):
    """Rendered PBS script must contain the solver run command and select directive."""
    gen = JobScriptGenerator(openfoam_adapter, default_config)
    script = gen.render(job_name="test_case")

    # The OpenFOAMAdapter.run_script without wrapper is "bash Allrun"
    assert "bash Allrun" in script, (
        f"Expected 'bash Allrun' in script, got:\n{script}"
    )

    # PBS resource directive must include the configured ncpus
    expected_select = f"#PBS -l select={default_config.ncpus}:ncpus={default_config.ncpus}"
    assert expected_select in script, (
        f"Expected '{expected_select}' in script, got:\n{script}"
    )


def test_pbs_script_has_shebang_and_queue(openfoam_adapter):
    """PBS script starts with #!/bin/bash and has the correct queue."""
    cfg = JobScriptConfig(queue="gpu", ncpus=4)
    gen = JobScriptGenerator(openfoam_adapter, cfg)
    script = gen.render()

    assert script.startswith("#!/bin/bash"), "Script must start with #!/bin/bash"
    assert "#PBS -q gpu" in script


def test_pbs_script_walltime(openfoam_adapter):
    """Walltime directive matches JobScriptConfig.walltime."""
    cfg = JobScriptConfig(walltime="24:00:00")
    gen = JobScriptGenerator(openfoam_adapter, cfg)
    script = gen.render()

    assert "#PBS -l walltime=24:00:00" in script


def test_pbs_script_mem_gb_included(openfoam_adapter):
    """When mem_gb is set the memory spec appears in the select directive."""
    cfg = JobScriptConfig(ncpus=8, mem_gb=32)
    gen = JobScriptGenerator(openfoam_adapter, cfg)
    script = gen.render()

    assert "mem=32GB" in script


def test_pbs_script_no_mem_when_none(openfoam_adapter):
    """When mem_gb is None no mem= token appears in the script."""
    cfg = JobScriptConfig(mem_gb=None)
    gen = JobScriptGenerator(openfoam_adapter, cfg)
    script = gen.render()

    assert "mem=" not in script


def test_slurm_script_contains_solver_command(openfoam_adapter):
    """Slurm script must also contain the solver run command."""
    cfg = JobScriptConfig(scheduler="slurm", ncpus=12, queue="gpu_partition")
    gen = JobScriptGenerator(openfoam_adapter, cfg)
    script = gen.render(job_name="slurm_case")

    assert "bash Allrun" in script
    assert "#SBATCH -n 12" in script
    assert "#SBATCH -p gpu_partition" in script


def test_render_run_script_override(openfoam_adapter):
    """run_script kwarg overrides adapter.run_script in the rendered output."""
    cfg = JobScriptConfig()
    gen = JobScriptGenerator(openfoam_adapter, cfg)
    script = gen.render(run_script="bash custom_run.sh")

    assert "bash custom_run.sh" in script
    assert "bash Allrun" not in script


def test_apptainer_wrapper_in_run_script():
    """OpenFOAMAdapter with apptainer_wrapper produces correct run_script."""
    adapter = OpenFOAMAdapter(apptainer_wrapper="OF9_RT.sh")
    cfg = JobScriptConfig()
    gen = JobScriptGenerator(adapter, cfg)
    script = gen.render()

    assert "bash Allrun OF9_RT.sh" in script


def test_invalid_scheduler_raises(openfoam_adapter):
    """Unknown scheduler name raises ValueError."""
    cfg = JobScriptConfig(scheduler="torque")
    gen = JobScriptGenerator(openfoam_adapter, cfg)
    with pytest.raises(ValueError, match="Unknown scheduler"):
        gen.render()


def test_pbs_job_name_directive(openfoam_adapter):
    """#PBS -N uses the job_name passed to render()."""
    cfg = JobScriptConfig()
    gen = JobScriptGenerator(openfoam_adapter, cfg)
    script = gen.render(job_name="my_sweep_042")

    assert "#PBS -N my_sweep_042" in script
