from typing import Optional

from argon2 import PasswordHasher, Type


class PasswordHasherSingleton:
    """Singleton password hasher with tuned Argon2id parameters."""

    _instance: Optional[PasswordHasher] = None

    @classmethod
    def get(cls) -> PasswordHasher:
        if cls._instance is None:
            # Tuned parameters for security (2026 recommendations)
            cls._instance = PasswordHasher(
                time_cost=4,  # 4 iterations
                memory_cost=65536,  # 64 MB
                parallelism=4,  # 4 threads
                hash_len=32,
                salt_len=16,
                type=Type.ID,  # Argon2id
            )
        return cls._instance
