"""Opt-in MiniLM pilot for Related notes. No model hub, downloads or remote inference."""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import stat
import struct
import time

from services.knowledge_text import matching_lines
from services.vault_access import VaultAccessError, _no_links, _parts, _path_input, _under
from services.vault_io import read_binary

MODEL = "all-MiniLM-L6-v2/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/quint8-avx2"
VERSION = 1
MAX_NOTES = 256
LINES = 3
THRESHOLD = 0.55
ASSETS = {
    "model.onnx": (23046789, "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
    "tokenizer.json": (466247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
}


def local_bytes(path, limit):
    _no_links(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit or info.st_nlink > 1:
        raise ValueError
    with read_binary(path) as stream:
        data = stream.read(limit + 1)
    if len(data) != info.st_size:
        raise ValueError
    return data


def configuration(policy, state, features):
    try:
        data = json.loads(local_bytes(state / "semantic.json", 16384))
        if data["enabled"] is not True or Path(data["root"]) != policy.root:
            return None
        roots = data["prefixes"]
        if not isinstance(roots, list) or not 1 <= len(roots) <= 16:
            return None
        prefixes = [_parts(_path_input(p)) for p in roots]
        if any(p[0].casefold() not in ("journal", "library") or not policy.allows(p) for p in prefixes):
            return None
        key = sha256(json.dumps([MODEL, VERSION, features, prefixes]).encode()).hexdigest()
        return key, prefixes
    except (OSError, ValueError, KeyError, TypeError, AttributeError, VaultAccessError):
        return None


def eligible(path, prefixes):
    return any(_under(path.split("/"), prefix) for prefix in prefixes)


def passages(text):
    result = {}
    try:
        for number, _, scoring in matching_lines(text, trends=True):
            sample = " ".join(scoring[:220].split())
            if len(sample) >= 8 and len(sample.split()) >= 2:
                result[number] = sample
                if len(result) == LINES:
                    break
    except ValueError:
        return {}
    return result


@lru_cache(maxsize=1)
def _engine(directory, signatures):
    import onnxruntime as ort
    from tokenizers import Tokenizer
    assets = {}
    for name, (size, expected) in ASSETS.items():
        data = local_bytes(directory / name, size)
        if sha256(data).hexdigest() != expected:
            raise ValueError
        assets[name] = data
    tokenizer = Tokenizer.from_str(assets["tokenizer.json"].decode("utf8"))
    tokenizer.enable_truncation(max_length=96)
    tokenizer.enable_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.log_severity_level = 4
    session = ort.InferenceSession(assets["model.onnx"], sess_options=options,
                                   providers=["CPUExecutionProvider"])
    return tokenizer, session


def encode(state, texts):
    import numpy as np
    directory = state / "semantic-model"
    signatures = []
    for name in ASSETS:
        path = directory / name
        _no_links(path)
        info = path.lstat()
        signatures.append((info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    tokenizer, session = _engine(directory, tuple(signatures))
    batch = tokenizer.encode_batch(texts)
    mask = np.asarray([row.attention_mask for row in batch], dtype=np.int64)
    inputs = {"input_ids": np.asarray([row.ids for row in batch], dtype=np.int64),
              "attention_mask": mask, "token_type_ids": np.zeros_like(mask)}
    hidden = session.run(None, {i.name: inputs[i.name] for i in session.get_inputs()})[0]
    pooled = (hidden * mask[:, :, None].astype("float32")).sum(axis=1)
    normalized = pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
    if normalized.shape != (len(texts), 384) or not np.isfinite(normalized).all():
        raise ValueError
    return normalized.astype("<f4")


def signature(key, rows, digests):
    check = sha256(key.encode())
    for path, number, vector in rows:
        check.update(json.dumps([path, number, digests[path]]).encode())
        check.update(vector)
    return check.hexdigest()


def build(policy, state, db, meta, documents, deadline):
    """Build all pilot rows or none, in the same private replacement as FTS."""
    config = configuration(policy, state, meta["features"])
    if not config:
        return
    key, prefixes = config
    info = meta["semantic"] = {"key": key, "status": "unavailable"}
    names = sorted(path for path in documents if eligible(path, prefixes))
    if len(names) > MAX_NOTES:
        info["status"] = "limit"
        return
    inputs = [(name, n, sample) for name in names
              for n, sample in passages(documents[name][0]).items()]
    rows = []
    # Leave time for the mandatory post-build inventory.
    stop = time.monotonic() + (deadline - time.monotonic()) * .5
    for start in range(0, len(inputs), 16):
        if time.monotonic() >= stop:
            info["status"] = "limit"
            return
        batch = inputs[start:start + 16]
        try:
            vectors = encode(state, [item[2] for item in batch])
        except Exception:
            # Optional libraries and native runtimes can fail with vendor exceptions.
            return
        rows.extend((name, n, vector.tobytes()) for (name, n, _), vector in zip(batch, vectors))
    if configuration(policy, state, meta["features"]) != config:
        return
    db.execute("CREATE TABLE semantic(path TEXT, line INTEGER, vector BLOB, PRIMARY KEY(path,line))")
    db.executemany("INSERT INTO semantic VALUES(?,?,?)", rows)
    info.update(status="ready", count=len(rows),
                checksum=signature(key, rows, {name: documents[name][1] for name in names}))


def rank(db, state, info, query, digests, prefixes):
    rows = db.execute("SELECT path,line,vector FROM semantic ORDER BY path,line LIMIT ?",
                      (MAX_NOTES * LINES + 1,)).fetchall()
    if (not rows or len(rows) > MAX_NOTES * LINES or len(rows) != info["count"]
            or any(not eligible(path, prefixes) or len(blob) != 384 * 4 for path, _, blob in rows)
            or signature(info["key"], rows, digests) != info["checksum"]):
        return []
    # The pilot is small enough for an exact scan. Keep the runtime optional.
    needle = encode(state, [query])[0].tolist()
    scores = (sum(a*b for a, b in zip(needle, struct.unpack("<384f", blob)))
              for _, _, blob in rows)
    return sorted(((float(score), path, number) for (path, number, _), score in zip(rows, scores)
                   if THRESHOLD <= score <= 1.001), reverse=True)


def supplement(policy, state, db, meta, digests, files, strategy, deadline):
    """Only fill empty slots. Never convert a failed live check into a result."""
    from services import vault_index as index
    info = meta.get("semantic")
    if not isinstance(info, dict) or info.get("status") != "ready" or len(strategy.matches) >= 3:
        return
    config = configuration(policy, state, index.FEATURE_VERSION)
    if not config or info.get("key") != config[0]:
        return
    query = " ".join(line.strip() for _, _, line in matching_lines(strategy.semantic_query) if line.strip())
    if not query:
        return
    try:
        ranked = rank(db, state, info, query, digests, config[1])
    except Exception:
        # Corrupt optional rows or a missing encoder leave lexical ranking intact.
        return
    extra = {}
    for score, path, number in ranked:
        index._check(deadline)
        digest = digests[path]
        if (not strategy.includes(path) or digest == strategy.active_digest
                or digest in strategy.matches or digest in extra):
            continue
        _, text, actual, stat_info = index._snapshot(policy, _path_input(path))
        if actual != digest or index._metadata(stat_info) != files[path]:
            raise VaultAccessError("index_stale")
        if number not in passages(text):
            return
        lines = text.splitlines()
        excerpt = lines[number-1][:220].strip()
        extra[digest] = {"path": path, "line": number, "excerpt": excerpt, "reason": [],
                         "similarity": round(score, 3), "passage": "\n".join(
                             line[:460] for line in lines[max(0, number-2):number+1])}
        if len(extra) + len(strategy.matches) >= 3:
            break
    return config, extra
