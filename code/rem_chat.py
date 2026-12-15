"""Local R1-P trial for explicitly authorized conversational histories."""
from rem_candidate import ReviewMemory

class RemMemory(ReviewMemory):
    """Keep the tested R1-P candidate pool. No role expansion or additional retrieval."""
    def __init__(self, database, owner_id, *, tokenizer_path=None):
        super().__init__(database, owner_id, tokenizer_path=tokenizer_path, policy='reuse')

__all__ = ["RemMemory"]
