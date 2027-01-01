"""The settings GaryCAD had when it was called FORMA. They work for one more version; the new name wins."""
import os

NEW, OLD = "GARY_", "FORMA_"


def both(name: str) -> tuple[str, ...]:
    """The names a setting may be stored under, the one that wins first."""
    return (name, OLD + name[len(NEW):]) if name.startswith(NEW) else (name,)


def carry_over(env=os.environ) -> None:
    for name in [name for name in env if name.startswith(OLD)]:
        env.setdefault(NEW + name[len(OLD):], env[name])
