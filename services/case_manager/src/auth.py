"""Who is calling, from the Keycloak access token, and what their role may do.

Identity comes only from the verified token. No request body or header can name the actor.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger(__name__)

# Asymmetric only. Accepting HS256 would let anyone sign a token with the public key.
ALGORITHMS = ["RS256"]
CLOCK_SKEW_SECONDS = 30


class Role(str, Enum):
    """Realm roles, as named in platform/infra/keycloak/fincrime-realm.json."""

    INVESTIGATOR = "investigator"
    CONTROLLER = "controller"
    LEGAL_REPRESENTATIVE = "legal_representative"
    FRAUD_ANALYST = "fraud_analyst"
    KYC_ANALYST = "kyc_analyst"
    DETECTION_MANAGER = "detection_manager"
    AUDITOR = "auditor"


# Fraud and KYC analysts are excluded: learning that a customer has an AML case is tipping-off.
AML_READERS = frozenset({Role.INVESTIGATOR, Role.CONTROLLER, Role.LEGAL_REPRESENTATIVE,
                         Role.DETECTION_MANAGER, Role.AUDITOR})


@dataclass(frozen=True)
class User:
    # Keycloak's `sub`: stable when the username changes.
    id: str
    username: str
    roles: frozenset[Role]

    def has(self, *roles: Role) -> bool:
        return not self.roles.isdisjoint(roles)


class TokenVerifier:
    """Checks an access token's signature, issuer, audience and expiry."""

    def __init__(self, issuer: str, audience: str, keys):
        self._issuer = issuer
        self._audience = audience
        self._keys = keys

    def verify(self, token: str) -> User:
        claims = jwt.decode(
            token, self._keys.get_signing_key_from_jwt(token).key,
            algorithms=ALGORITHMS, audience=self._audience, issuer=self._issuer,
            leeway=CLOCK_SKEW_SECONDS,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        known = {role.value for role in Role}
        granted = claims.get("realm_access", {}).get("roles", [])
        return User(id=claims["sub"],
                    username=claims.get("preferred_username", claims["sub"]),
                    roles=frozenset(Role(name) for name in granted if name in known))


@lru_cache(maxsize=1)
def get_verifier() -> TokenVerifier:
    """Build the verifier from the environment. Raises KeyError when it is not configured."""
    # The keys are fetched from inside the network, while the issuer is the public URL.
    return TokenVerifier(issuer=os.environ["OIDC_ISSUER"],
                         audience=os.getenv("OIDC_AUDIENCE", "case-api"),
                         keys=jwt.PyJWKClient(os.environ["OIDC_JWKS_URL"], timeout=5))


_bearer = HTTPBearer(auto_error=False)


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
                 verifier: TokenVerifier = Depends(get_verifier)) -> User:
    """Return the caller, or answer 401. Answers 503 when the signing keys are unreachable."""
    if credentials is None:
        raise HTTPException(401, "sign in first", headers={"WWW-Authenticate": "Bearer"})
    try:
        return verifier.verify(credentials.credentials)
    except jwt.PyJWKClientConnectionError as exc:
        logger.error("identity provider unreachable: %s", exc)
        raise HTTPException(503, "identity provider unreachable") from exc
    except (jwt.PyJWTError, ValueError) as exc:
        logger.info("rejected access token: %s", exc)
        raise HTTPException(401, "invalid or expired access token",
                            headers={"WWW-Authenticate": "Bearer"}) from exc


def require(*roles: Role):
    """A dependency that returns the caller if they hold any of the roles, else answers 403."""
    def check(user: User = Depends(current_user)) -> User:
        if not user.has(*roles):
            raise HTTPException(403, "your role does not allow this")
        return user

    return check
