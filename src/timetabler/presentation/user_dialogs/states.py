from aiogram.fsm.state import State, StatesGroup


class UserMenuSG(StatesGroup):
    main = State()
    role_pick = State()
    teacher_self = State()
    pick_main = State()
    subscriptions = State()
    groups = State()
    browse = State()
    browse_pick = State()
    teachers = State()
    teacher_add = State()
    teacher_remove_confirm = State()
    feedback = State()


class GroupSetupSG(StatesGroup):
    chats_list = State()
    pick_groups = State()
    settings = State()
    pin_denied = State()
    add_chat = State()
