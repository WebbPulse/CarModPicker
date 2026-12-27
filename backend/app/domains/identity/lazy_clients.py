"""AWS clients for the identity routers that are built on first use, not at cold start.

Building a boto3 client loads botocore's endpoint and service models, which on a cold
Lambda costs more than serving the request that needs it. The identity routers are built
in the `api` function's init, so they take these stand-ins, and only a request that signs,
verifies or sends mail pays for the client it uses.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:  # pragma: no cover
    from collections.abc import Callable, Mapping

    from webbpulse.identity import IdentitySettings, KmsClient
    from webbpulse.identity.email import SesV2Client

ClientT = TypeVar("ClientT")


class LazyClient[ClientT]:
    """Holds a client factory and calls it once, on the first attribute read.

    Every attribute is forwarded to the built client, so a method the protocol does not
    name, such as KMS `decrypt` for the envelope cipher, still reaches it. A factory that
    raises is not cached, so the next use retries.
    """

    def __init__(self, factory: Callable[[], ClientT]) -> None:
        """Hold the factory without calling it.

        Args:
            factory: Builds the real client, for example `lambda: boto3.client("kms")`.
        """
        self._factory = factory
        self._client: ClientT | None = None
        self._lock = threading.Lock()

    @property
    def built(self) -> bool:
        """Whether the real client has been built yet."""
        return self._client is not None

    def resolve(self) -> ClientT:
        """The real client, built under a lock the first time.

        Returns:
            The same client on every call once built.
        """
        client = self._client
        if client is not None:
            return client
        with self._lock:
            if self._client is None:
                self._client = self._factory()
            return self._client

    def __getattr__(self, name: str) -> Any:
        """Forward an attribute the stand-in does not define to the real client.

        Args:
            name: The attribute to read.

        Returns:
            The real client's attribute.
        """
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.resolve(), name)


class LazyKmsClient(LazyClient["KmsClient"]):
    """A `KmsClient` whose boto3 client is built on the first signature or key read."""

    def sign(
        self,
        *,
        KeyId: str,  # noqa: N803
        Message: bytes,  # noqa: N803
        MessageType: str,  # noqa: N803
        SigningAlgorithm: str,  # noqa: N803
    ) -> Mapping[str, Any]:
        """Sign through the real client.

        Args:
            KeyId: The KMS key to sign with.
            Message: The digest or message to sign.
            MessageType: `DIGEST` or `RAW`.
            SigningAlgorithm: The KMS signing algorithm.

        Returns:
            The KMS `Sign` response.
        """
        return self.resolve().sign(
            KeyId=KeyId,
            Message=Message,
            MessageType=MessageType,
            SigningAlgorithm=SigningAlgorithm,
        )

    def get_public_key(self, *, KeyId: str) -> Mapping[str, Any]:  # noqa: N803
        """Read a public key through the real client.

        Args:
            KeyId: The KMS key whose public half to read.

        Returns:
            The KMS `GetPublicKey` response.
        """
        return self.resolve().get_public_key(KeyId=KeyId)


class LazySesV2Client(LazyClient["SesV2Client"]):
    """An `SesV2Client` whose boto3 client is built on the first send."""

    def send_email(self, **kwargs: Any) -> Any:
        """Send through the real client.

        Args:
            kwargs: The SES v2 `SendEmail` parameters.

        Returns:
            The SES v2 `SendEmail` response.
        """
        return self.resolve().send_email(**kwargs)


def lazy_signing_client(identity_settings: IdentitySettings) -> KmsClient:
    """The signing client the `IDENTITY_SIGNER` switch selects, built on first use.

    The in-process local signer costs nothing to build and is returned as it is; the KMS
    client is wrapped so the router build creates no boto3 client.

    Args:
        identity_settings: The identity settings naming the signer.

    Returns:
        A client satisfying the package's `KmsClient` protocol.
    """
    from webbpulse.identity import signing_client  # noqa: PLC0415

    if identity_settings.signer == "local":
        return signing_client(identity_settings)
    return LazyKmsClient(lambda: signing_client(identity_settings))


def lazy_sesv2_client() -> LazySesV2Client:
    """An SES v2 client built on the first send.

    Returns:
        The stand-in, which builds `boto3.client("sesv2")` when first used.
    """

    def build() -> SesV2Client:
        """Build the real SES v2 client.

        Returns:
            A boto3 SES v2 client.
        """
        import boto3  # noqa: PLC0415

        return boto3.client("sesv2")

    return LazySesV2Client(build)
