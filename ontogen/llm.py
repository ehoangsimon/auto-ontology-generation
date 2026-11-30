"""Model access. Every call is typed, cached on disk, and identified by (task, key).

The cache makes any interrupted run free to retry: only missing answers are paid for.
`ReplayLLM` serves canned answers so the whole flow runs without an API key.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TypeVar

from openai import APIConnectionError, APIStatusError, InternalServerError, LengthFinishReasonError, OpenAI, OpenAIError, RateLimitError
from pydantic import BaseModel, ValidationError

from . import runlog

T = TypeVar("T", bound=BaseModel)


class LLM(Protocol):
    workers: int
    batch_lines: int

    def complete(self, task: str, key: str, system: str, user: str, schema: type[T]) -> T: ...

    def embed(self, texts: list[str]) -> list[list[float]] | None: ...


class LLMError(RuntimeError):
    pass


class SchemaError(LLMError):
    """The model answered, but not in the required form."""


TASK_FR = {
    "extract_terms": "lecture", "consolidate_terms": "consolidation", "merge_batches": "regroupement",
    "propose_categories": "catégories", "draft_classes": "classes", "audit_classes": "contrôle des classes",
    "draft_attributes": "attributs", "extract_facts": "liens", "group_relations": "relations", "hierarchy": "hiérarchie",
    "cover_cq": "question", "instruct": "demande", "translate": "libellés", "find_duplicates": "doublons",
    "final_review": "vérification finale", "link": "termes standard", "trial_extract": "essai",
}

# Tasks that run once per chunk go to the cheaper model.
FAST_TASKS = {"extract_terms", "extract_facts", "trial_extract"}


@dataclass(frozen=True)
class Provider:
    name: str
    key: str | None  # environment variable holding the API key; None for a local server
    base_url: str | None
    model: str
    fast: str
    embedding: str | None
    workers: int
    chunk_chars: int  # documents are cut to this size
    batch_lines: int  # candidate terms consolidated per call
    tokens_per_minute: int | None = None  # plan limit; prompt + reserved answer must fit in it


PROVIDERS = {
    # Groq (groq.com), not xAI's Grok. Sized for 8 000 tokens/minute; no embeddings offered.
    "groq": Provider("groq", "GROQ_API_KEY", "https://api.groq.com/openai/v1",
                     "openai/gpt-oss-120b", "openai/gpt-oss-20b", None, 1, 5_000, 25, 8_000),
    "openai": Provider("openai", "OPENAI_API_KEY", None,
                       "gpt-6.2-sol", "gpt-6.1-terra", "text-embedding-3-small", 6, 12_000, 400),
    # Local Ollama (ollama.com): no quota, nothing leaves the machine, slower and less capable.
    "ollama": Provider("ollama", None, "http://localhost:11434", "qwen3:4b", "qwen3:4b", None, 1, 4_000, 20),
}


def provider() -> Provider:
    """ONTOLOGY_PROVIDER, else whichever key is set (Groq first)."""
    name = os.getenv("ONTOLOGY_PROVIDER")
    if name and name not in PROVIDERS:
        raise LLMError(f"ONTOLOGY_PROVIDER inconnu : « {name} » (utilisez {' ou '.join(PROVIDERS)})")
    return PROVIDERS[name or next((n for n, p in PROVIDERS.items() if p.key and os.getenv(p.key)), "groq")]


BAD_JSON = ("failed_generation", "json_validate_failed", "does not match the expected schema")
MAX_WAIT = 120  # seconds: a longer wait means a daily quota, not a per-minute one


class OpenAILLM:
    """Any OpenAI-compatible chat endpoint with strict JSON-schema output."""

    def __init__(self, cache_dir: Path):
        self.p = provider()
        if self.p.key and not os.getenv(self.p.key):
            raise LLMError(f"{self.p.key} n'est pas renseignée : copiez .env.example en .env et complétez-le")
        if self.p.key:
            # retries are handled here, to respect the provider's own waiting time
            self.client = OpenAI(api_key=os.environ[self.p.key], base_url=self.p.base_url, max_retries=0, timeout=600)
        else:
            self.url = (os.getenv("OLLAMA_HOST") or self.p.base_url).rstrip("/")
            if not self.url.startswith("http"):
                self.url = "http://" + self.url
        self.model = os.getenv("ONTOLOGY_LLM_MODEL") or self.p.model
        self.fast = os.getenv("ONTOLOGY_FAST_MODEL") or self.p.fast
        self.embedding = self.p.embedding and (os.getenv("ONTOLOGY_EMBEDDING_MODEL") or self.p.embedding)
        self.workers, self.batch_lines = self.p.workers, self.p.batch_lines
        self.cache = cache_dir
        self.log = runlog.project_logger(cache_dir.parent)
        self.cache.mkdir(parents=True, exist_ok=True)

    def _cached(self, parts: list[str]) -> Path:
        return self.cache / (hashlib.sha256("\0".join(parts).encode()).hexdigest() + ".json")

    def _write(self, path: Path, text: str) -> None:
        tmp = path.with_suffix(f".{os.getpid()}.{id(text)}.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)

    def _call(self, what: str, fn):
        for attempt in range(1, 9):
            try:
                return fn()
            except RateLimitError as err:
                try:
                    wait = float(err.response.headers.get("retry-after") or 2 ** attempt)
                except ValueError:
                    wait = 2.0 ** attempt
                self.log.info("  … limite de débit sur %s, attente de %.0f s", what, wait)
                if wait > MAX_WAIT:
                    raise LLMError(f"{what} : quota {self.p.name} atteint, de nouveau disponible dans {wait / 60:.0f} min. "
                                   "Les réponses déjà obtenues sont gardées : relancez la même étape plus tard.") from err
                last = err
            except (APIConnectionError, InternalServerError) as err:
                wait, last = 2.0 ** attempt, err
                self.log.info("  … %s (%s), nouvel essai dans %.0f s", what, type(err).__name__, wait)
            except APIStatusError as err:
                if err.status_code == 413:
                    raise LLMError(f"{what} : la demande est trop grande pour cet abonnement {self.p.name}") from err
                bad_json = any(x in str(err) for x in BAD_JSON)
                if not bad_json:
                    raise LLMError(f"{what} a échoué : {err}") from err
                if attempt >= 3:
                    raise SchemaError(f"{what} : la réponse ne respecte pas le format demandé") from err
                wait, last = 1.0, err
                self.log.info("  … %s : réponse hors format, nouvel essai", what)
            except (LengthFinishReasonError, ValidationError) as err:
                raise SchemaError(f"{what} : la réponse est tronquée ou mal formée") from err
            except OpenAIError as err:
                raise LLMError(f"{what} a échoué : {err}") from err
            if attempt < 8:
                time.sleep(min(wait + 0.5, MAX_WAIT))
        raise LLMError(f"{what} a échoué après plusieurs essais : {last}") from last

    def complete(self, task: str, key: str, system: str, user: str, schema: type[T]) -> T:
        model = self.fast if task in FAST_TASKS else self.model
        path = self._cached([self.p.name, model, json.dumps(schema.model_json_schema(), sort_keys=True), system, user])
        if path.exists():
            self.log.info("  ✓ %s/%s : repris d'une exécution précédente", TASK_FR.get(task, task), key[:60])
            return schema.model_validate_json(path.read_text(encoding="utf-8"))
        extra: dict = {}
        if "gpt-oss" in model:
            extra["reasoning_effort"] = "low" if task in FAST_TASKS else "medium"
        tpm = int(os.getenv("ONTOLOGY_TPM") or self.p.tokens_per_minute or 0)
        if tpm:
            prompt = (len(system) + len(user) + len(json.dumps(schema.model_json_schema()))) // 3
            extra["max_completion_tokens"] = tpm - prompt - 200
            if extra["max_completion_tokens"] < 1_000:
                raise LLMError(f"{task}/{key} : environ {prompt} jetons en entrée ne laissent pas de place à la réponse dans "
                               f"{tpm} jetons par minute. Réduisez le périmètre, ou augmentez ONTOLOGY_TPM si l'abonnement {self.p.name} le permet")
        if self.p.name == "openai":
            extra["store"] = False

        def ask(name: str):
            return self._call(f"{task}/{key[:60]} ({name})", lambda: self.client.chat.completions.parse(
                model=name,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format=schema,
                **extra,
            ))

        begun = time.time()
        self.log.info("  → %s/%s (%s)", TASK_FR.get(task, task), key[:60], model)
        if not self.p.key:
            parsed = self._local(f"{task}/{key[:60]} ({model})", model, system, user, schema)
            self.log.info("  ✓ %s/%s en %.0f s", TASK_FR.get(task, task), key[:60], time.time() - begun)
            self._write(path, parsed.model_dump_json())
            return parsed
        try:
            response = ask(model)
        except SchemaError:
            # reasoning is paid from the answer's budget, so a cut-off answer may fit with less of it;
            # and the larger model follows schemas better
            if model == self.model and extra.get("reasoning_effort", "low") == "low":
                raise
            if "reasoning_effort" in extra:
                extra["reasoning_effort"] = "low"
            self.log.info("  … %s/%s : nouvel essai avec %s, moins de raisonnement", TASK_FR.get(task, task), key[:60], self.model)
            response = ask(self.model)
        u = getattr(response, "usage", None)
        self.log.info("  ✓ %s/%s en %.0f s%s", TASK_FR.get(task, task), key[:60], time.time() - begun,
                      f" ({u.prompt_tokens} jetons en entrée, {u.completion_tokens} en sortie)" if u else "")
        parsed = response.choices[0].message.parsed
        if parsed is None:
            raise LLMError(f"{task}/{key} : le modèle n'a pas renvoyé de réponse exploitable (refus ou troncature)")
        self._write(path, parsed.model_dump_json())
        return parsed

    def _local(self, what: str, model: str, system: str, user: str, schema: type[T]) -> T:
        """Ollama's own API: unlike its OpenAI-compatible one, it lets us set the context size."""
        import httpx

        ctx = int(os.getenv("OLLAMA_NUM_CTX") or 16_384)
        body = {
            "model": model, "stream": False, "think": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": schema.model_json_schema(),
            "options": {"num_ctx": ctx, "temperature": 0.2},
        }
        if (len(system) + len(user)) // 3 > ctx - 2_000:
            raise LLMError(f"{what} : la demande dépasse le contexte de {ctx} jetons ; augmentez OLLAMA_NUM_CTX")
        for attempt in (1, 2):
            try:
                r = httpx.post(f"{self.url}/api/chat", json=body, timeout=1_800)
            except httpx.HTTPError as err:
                raise LLMError(f"{what} : Ollama ne répond pas à {self.url}. Lancez l'application Ollama "
                               "(ou `ollama serve`) et réessayez") from err
            if r.status_code == 404:
                raise LLMError(f"{what} : le modèle {model} n'est pas installé. Lancez `ollama pull {model}`")
            if r.status_code != 200:
                raise LLMError(f"{what} a échoué : {r.text[:300]}")
            out = r.json()
            try:
                if out.get("done_reason") == "length":
                    raise ValueError("cut off")
                return schema.model_validate_json(out["message"]["content"])
            except (ValueError, KeyError) as err:
                if attempt == 2:
                    raise SchemaError(f"{what} : la réponse est tronquée ou mal formée") from err
                self.log.info("  … %s : réponse hors format, nouvel essai", what)
        raise AssertionError("unreachable")

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        if not self.embedding:
            return None
        out: dict[int, list[float]] = {}
        todo = []
        for i, t in enumerate(texts):
            path = self._cached([self.embedding, t])
            if path.exists():
                out[i] = json.loads(path.read_text())
            else:
                todo.append(i)
        for start in range(0, len(todo), 256):
            batch = todo[start:start + 256]
            data = self._call(f"embedding ({self.embedding})", lambda: self.client.embeddings.create(
                model=self.embedding, input=[texts[i] or " " for i in batch]).data)
            for i, d in zip(batch, data):
                out[i] = d.embedding
                self._write(self._cached([self.embedding, texts[i]]), json.dumps(d.embedding))
        return [out[i] for i in range(len(texts))]


class ReplayLLM:
    """Canned answers from `<dir>/<task>.json`, a map of key -> answer ("*" = default)."""

    workers, batch_lines = 4, 400

    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.log = None

    def complete(self, task: str, key: str, system: str, user: str, schema: type[T]) -> T:
        path = self.dir / f"{task}.json"
        answers = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        answer = answers.get(key, answers.get("*"))
        if answer is None:
            raise LLMError(f"le mode démo n'a pas de réponse enregistrée pour {task}/{key}")
        return schema.model_validate(_fill(answer, schema))

    def embed(self, texts: list[str]) -> None:
        return None


def _fill(answer, schema):
    """Let canned answers omit null fields (the real schemas have no defaults)."""
    from .schema import Edit

    if isinstance(answer, dict):
        return {
            k: [({**{f: None for f in Edit.model_fields}, "rationale": "", **e}) for e in v] if k == "edits" else v
            for k, v in answer.items()
        }
    return answer


def make_llm(project_dir: Path) -> LLM:
    replay = os.getenv("ONTOGEN_REPLAY")
    marker = project_dir / "replay.txt"
    if marker.exists():
        replay = marker.read_text().strip()
    if not replay:
        return OpenAILLM(project_dir / "cache")
    llm = ReplayLLM(Path(replay))
    llm.log = runlog.project_logger(project_dir)
    return llm
