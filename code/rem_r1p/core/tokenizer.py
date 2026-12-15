"""Explicit local reference tokenizer; never advertises a provider context size."""
import hashlib
import json
from pathlib import Path


class LocalTokenizer:
    def __init__(self, path):
        path = Path(path).resolve(strict=True)
        from tokenizers import Tokenizer
        # Loading an existing JSON uses no remote model, credentials or network.
        frozen_bytes = path.read_bytes()
        self._tokenizer = Tokenizer.from_str(frozen_bytes.decode('utf-8'))
        self._tokenizer.no_truncation()
        self._tokenizer.no_padding()
        self.identity = {
            'kind': 'local_reference_tokenizer',
            'path': str(path),
            'sha256': hashlib.sha256(frozen_bytes).hexdigest(),
            'model_type': json.loads(frozen_bytes)['model']['type'],
            'add_special_tokens': False,
            'provider_tokenizer_verified': False,
            'native_context_capacity_verified': False,
        }

    def count(self, text):
        if not isinstance(text, str):
            raise TypeError('token count requires text')
        return len(self._tokenizer.encode(text, add_special_tokens=False).ids)
