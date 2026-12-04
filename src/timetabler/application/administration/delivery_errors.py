from timetabler.application.models import FailedDelivery
from timetabler.application.ports.repositories import DeliveryRepository


class DeliveryErrorsService:
    def __init__(self, deliveries: DeliveryRepository) -> None:
        self.deliveries = deliveries

    async def recent_failed(self, limit: int = 50) -> list[FailedDelivery]:
        return await self.deliveries.recent_failed(limit)

    async def get_failed(self, delivery_id: int) -> FailedDelivery | None:
        return await self.deliveries.get_failed(delivery_id)

    async def delete(self, delivery_id: int) -> bool:
        return await self.deliveries.delete(delivery_id)
