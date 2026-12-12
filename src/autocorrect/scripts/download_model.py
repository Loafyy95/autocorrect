"""Download GGUF model for autocorrect."""

import hashlib
import os
import sys
from pathlib import Path

import requests
from tqdm import tqdm

from autocorrect.constants import MODEL_DIR, MODEL_FILENAME, MODEL_URL, MODEL_SHA256
from autocorrect.utils import get_logger

logger = get_logger(__name__)

MODEL_PATH = MODEL_DIR / MODEL_FILENAME


def verify_checksum(filepath: Path, expected_sha256: str) -> bool:
    """Verify file SHA256 checksum. Fails closed if the expected hash is malformed."""
    expected = (expected_sha256 or "").lower()
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        logger.error(f"Invalid expected SHA256: {expected_sha256!r} — refusing to trust the file")
        return False

    sha256_hash = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256_hash.update(chunk)
    return sha256_hash.hexdigest() == expected


def download_model(force: bool = False) -> bool:
    """Download the GGUF model from Hugging Face."""
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    if MODEL_PATH.exists() and not force:
        if verify_checksum(MODEL_PATH, MODEL_SHA256):
            logger.info(f"Model already exists: {MODEL_PATH}")
            return True
        else:
            logger.warning("Existing model checksum mismatch, re-downloading")
            MODEL_PATH.unlink()

    logger.info(f"Downloading model from {MODEL_URL}")
    logger.info(f"Destination: {MODEL_PATH}")

    # Download to .part and verify before replacing: a failed download can
    # never destroy an existing good model, and a partial file never ships.
    part_path = MODEL_PATH.with_name(MODEL_PATH.name + ".part")

    try:
        response = requests.get(MODEL_URL, stream=True, timeout=30)
        response.raise_for_status()

        total_size = int(response.headers.get('content-length', 0))

        with open(part_path, 'wb') as f, tqdm(
            desc=MODEL_FILENAME,
            total=total_size,
            unit='B',
            unit_scale=True,
            unit_divisor=1024,
        ) as pbar:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    pbar.update(len(chunk))

        if not verify_checksum(part_path, MODEL_SHA256):
            logger.error("Model checksum verification failed!")
            part_path.unlink(missing_ok=True)
            return False

        os.replace(part_path, MODEL_PATH)

        logger.info(f"Model downloaded successfully: {MODEL_PATH}")
        return True

    except requests.RequestException as e:
        logger.error(f"Download failed: {e}")
        part_path.unlink(missing_ok=True)
        return False
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        part_path.unlink(missing_ok=True)
        return False


def main() -> int:
    """Script entry point."""
    from autocorrect.utils import setup_logging
    setup_logging("download_model")

    force = "--force" in sys.argv
    if download_model(force):
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())