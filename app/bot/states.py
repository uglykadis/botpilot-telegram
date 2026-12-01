from aiogram.fsm.state import State, StatesGroup


class ContactFlow(StatesGroup):
    phone = State()  # ждём телефон, чтобы завершить запись/заказ (данные — в FSM "pending")


class SupportFlow(StatesGroup):
    message = State()  # ждём сообщение для поддержки
