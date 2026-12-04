from timetabler.application.models import UserAccount
from timetabler.application.ports.repositories import UserAccountRepository


class UserDirectory:
    def __init__(self, accounts: UserAccountRepository) -> None:
        self.accounts = accounts

    async def get_account(self, user_id: int) -> UserAccount | None:
        return await self.accounts.get_account(user_id)

    async def list_accounts(self) -> list[UserAccount]:
        return await self.accounts.list_accounts()
