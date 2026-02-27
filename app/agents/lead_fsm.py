from dataclasses import dataclass, field

VALID_STATES = ['IDLE', 'COLLECTING_NAME', 'COLLECTING_PHONE', 'COLLECTING_REQUIREMENT', 'COMPLETE']


@dataclass
class LeadFSM:
    state: str = 'IDLE'
    data: dict[str, str] = field(default_factory=dict)

    def transition(self, user_input: str) -> tuple[str, str | None]:
        if self.state not in VALID_STATES:
            self.state = 'IDLE'
        if self.state == 'IDLE':
            self.state = 'COLLECTING_NAME'
            return self.state, None
        if self.state == 'COLLECTING_NAME':
            self.data['name'] = user_input
            self.state = 'COLLECTING_PHONE'
            return self.state, None
        if self.state == 'COLLECTING_PHONE':
            self.data['phone'] = user_input
            self.state = 'COLLECTING_REQUIREMENT'
            return self.state, None
        if self.state == 'COLLECTING_REQUIREMENT':
            self.data['requirement'] = user_input
            self.state = 'COMPLETE'
            return self.state, 'complete'
        return self.state, None
