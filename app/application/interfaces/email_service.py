from abc import ABC, abstractmethod


class EmailNotConfiguredError(Exception):
    """The server has no email account set up."""


class EmailSendError(Exception):
    """The email provider refused or could not be reached."""


class EmailService(ABC):
    @property
    @abstractmethod
    def configured(self) -> bool: ...

    @abstractmethod
    async def send(self, to: str, subject: str, text: str) -> None:
        """Raises EmailSendError when the email could not be sent."""
