"""Explicit Kubernetes command scope; does not execute commands."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class ExecutionScope:
    context: str
    namespace: str

    def __post_init__(self):
        if (
            not isinstance(self.context, str)
            or not self.context
            or self.context != self.context.strip()
            or any(character.isspace() for character in self.context)
            or self.context.startswith("-")
        ):
            raise ValueError("An explicit, nonblank context is required.")

        if (
            not isinstance(self.namespace, str)
            or len(self.namespace) > 63
            or not re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?",
                self.namespace,
            )
        ):
            raise ValueError("A valid explicit namespace is required.")

    def command(self, *args, cluster_scoped=False):
        arguments = [str(argument) for argument in args]
        forbidden = {
            "--context", "--namespace", "--all-namespaces",
            "--kubeconfig", "--server", "--cluster", "--user",
            "--token", "--username", "--password",
            "--client-certificate", "--client-key",
            "--certificate-authority", "--insecure-skip-tls-verify",
            "--tls-server-name", "--as", "--as-group", "--as-uid",
        }
        for argument in arguments:
            option = argument.split("=", 1)[0]
            short_override = (
                argument.startswith(("-n", "-A", "-s"))
                and not argument.startswith("--")
            )
            if option in forbidden or short_override:
                raise ValueError(
                    f"Command may not override its execution scope: {argument}"
                )

        command = ["kubectl", "--context", self.context]
        if not cluster_scoped:
            command.extend(["--namespace", self.namespace])
        return command + arguments
