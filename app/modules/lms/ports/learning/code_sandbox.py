"""Port of the isolated code sandbox used by server-side grading."""

from typing import Protocol

from app.modules.lms.domain.learning.code_grading import SandboxJob, SandboxRun


class CodeSandbox(Protocol):
    """Runs one learner program for one test under hard limits."""

    async def run(self, job: SandboxJob) -> SandboxRun:
        """Run the job; limits and program faults come back as ``SandboxRun.error``.

        Raises:
            GradeSubmissionInvalidError: The submitted module is not a WASI command.
            GradeRuntimeUnavailableError: The runtime files are not installed.
        """
        ...
