from aiogram.fsm.state import State, StatesGroup


class RegistrationStates(StatesGroup):
    waiting_name = State()
    waiting_phone = State()


class HelpRequestStates(StatesGroup):
    waiting_title = State()
    waiting_description = State()


class CoordinatorEventStates(StatesGroup):
    title = State()
    description = State()


class CoordinatorSlotStates(StatesGroup):
    starts = State()
    ends = State()
    skills = State()


class CoordinatorEditEventStates(StatesGroup):
    value = State()


class CoordinatorEditSlotStates(StatesGroup):
    value = State()


class HelpReviewCommentStates(StatesGroup):
    text = State()


class SkillManageStates(StatesGroup):
    add_name = State()
    rename = State()


class ProfileEditStates(StatesGroup):
    name = State()
    waiting_phone_contact = State()


class BroadcastStates(StatesGroup):
    message = State()


class DeleteProfileStates(StatesGroup):
    awaiting_confirm = State()


class EmergencyRequestStates(StatesGroup):
    title = State()
    description = State()
