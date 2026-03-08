"""
PBS / Slurm job script generator.

Renders a scheduler script from a :class:`SchedulerConfig` and a
:class:`~hpc_sim.solvers.base.SolverAdapter` using Jinja2 templates.
No SSH — pure Python, safe to use in unit tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from jinja2 import Environment, BaseLoader


# ── Scheduler config ────────────────────────────────────────────────────────

@dataclass
class JobScriptConfig:
    """Per-job scheduling parameters.

    These complement the project-level :class:`~hpc_sim.core.config.SchedulerConfig`
    and are used when rendering a concrete PBS / Slurm script for a single case.

    Attributes
    ----------
    ncpus:
        Number of CPUs to request.
    walltime:
        Walltime string, PBS format ``HH:MM:SS``.
    queue:
        Queue / partition name.
    scheduler:
        ``"pbs"`` or ``"slurm"``.
    mem_gb:
        Memory in GB.  ``None`` = rely on scheduler defaults.
    job_name:
        Human-readable job name written to ``#PBS -N`` / ``#SBATCH -J``.
    project:
        Accounting project / allocation name (optional).
    extra_directives:
        Raw extra header lines inserted verbatim after the standard directives.
    """

    ncpus: int = 6
    walltime: str = "08:00:00"
    queue: str = "workq"
    scheduler: str = "pbs"          # "pbs" | "slurm"
    mem_gb: Optional[int] = None
    job_name: str = "hpc-sim"
    project: Optional[str] = None
    extra_directives: list[str] = field(default_factory=list)


# ── Jinja2 templates ─────────────────────────────────────────────────────────

_PBS_TEMPLATE = """\
#!/bin/bash
#PBS -N {{ job_name }}
#PBS -q {{ cfg.queue }}
#PBS -l select={{ cfg.ncpus }}:ncpus={{ cfg.ncpus }}{% if cfg.mem_gb %}:mem={{ cfg.mem_gb }}GB{% endif %}

#PBS -l walltime={{ cfg.walltime }}
{%- if cfg.project %}
#PBS -P {{ cfg.project }}
{%- endif %}
{%- for line in cfg.extra_directives %}
{{ line }}
{%- endfor %}

cd $PBS_O_WORKDIR

{{ run_script }}
"""

_SLURM_TEMPLATE = """\
#!/bin/bash
#SBATCH -J {{ job_name }}
#SBATCH -p {{ cfg.queue }}
#SBATCH -n {{ cfg.ncpus }}
#SBATCH -t {{ cfg.walltime }}
{%- if cfg.mem_gb %}
#SBATCH --mem={{ cfg.mem_gb }}G
{%- endif %}
{%- if cfg.project %}
#SBATCH -A {{ cfg.project }}
{%- endif %}
{%- for line in cfg.extra_directives %}
{{ line }}
{%- endfor %}

{{ run_script }}
"""

_TEMPLATES = {
    "pbs": _PBS_TEMPLATE,
    "slurm": _SLURM_TEMPLATE,
}


# ── Generator ────────────────────────────────────────────────────────────────

class JobScriptGenerator:
    """Render PBS / Slurm scripts from a solver adapter and a config.

    Args:
        adapter: Any object satisfying :class:`~hpc_sim.solvers.base.SolverAdapter`
                 (needs ``run_script``, ``name`` attributes).
        config:  :class:`JobScriptConfig` with scheduler parameters.

    Example::

        gen = JobScriptGenerator(OpenFOAMAdapter(), JobScriptConfig(ncpus=12))
        script = gen.render(job_name="lid_cavity")
        print(script)
    """

    def __init__(self, adapter, config: Optional[JobScriptConfig] = None) -> None:
        self.adapter = adapter
        self.config = config or JobScriptConfig()

    def render(
        self,
        *,
        job_name: Optional[str] = None,
        run_script: Optional[str] = None,
    ) -> str:
        """Render the job script.

        Args:
            job_name: Override the job name (defaults to ``config.job_name``).
            run_script: Override the run command (defaults to
                ``adapter.run_script``).

        Returns:
            Rendered job script as a string.
        """
        scheduler = self.config.scheduler.lower()
        template_src = _TEMPLATES.get(scheduler)
        if template_src is None:
            raise ValueError(
                f"Unknown scheduler {scheduler!r}. Expected 'pbs' or 'slurm'."
            )

        env = Environment(loader=BaseLoader(), keep_trailing_newline=True)
        template = env.from_string(template_src)

        return template.render(
            cfg=self.config,
            job_name=job_name or self.config.job_name,
            run_script=run_script or self.adapter.run_script,
        )

    def write(self, path, **render_kwargs) -> None:
        """Render and write the script to *path*."""
        from pathlib import Path
        Path(path).write_text(self.render(**render_kwargs))
