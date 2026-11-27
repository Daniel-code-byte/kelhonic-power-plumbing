"""Thin HTTP client for KRA eTIMS OSCU. Uses only the standard library."""
import json
import logging
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)
SUCCESS = "000"


class EtimsError(Exception):
    def __init__(self, message, code="", data=None):
        super().__init__(message)
        self.code = code
        self.data = data


def call(cfg, path, payload, include_key=True, timeout=30):
    """POST to an OSCU function. tin/bhfId/cmcKey travel in the body (per KRA's spec) and as headers (as many integrators do)."""
    body = {"tin": cfg.kra_pin, "bhfId": cfg.branch_id, **payload}
    headers = {"Content-Type": "application/json", "Accept": "application/json", "tin": cfg.kra_pin, "bhfId": cfg.branch_id}
    if include_key:
        key = cfg.get_cmc_key()
        body.setdefault("cmcKey", key)
        headers["cmcKey"] = key
    url = cfg.base_url.rstrip("/") + "/" + path.lstrip("/")
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raise EtimsError(f"KRA eTIMS returned HTTP {e.code}", code=str(e.code))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise EtimsError(f"Could not reach KRA eTIMS: {getattr(e, 'reason', e)}", code="network")
    except ValueError:
        raise EtimsError("KRA eTIMS sent a response that isn't JSON", code="bad_json")
    code = str(data.get("resultCd", ""))
    if code != SUCCESS:
        raise EtimsError(data.get("resultMsg") or f"KRA eTIMS refused the request (code {code})", code=code, data=data)
    return data
