class Problem(ValueError):
    def __init__(self, code, message, location='', status=422, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.location = location
        self.status = status
        self.details = dict(details or {})

    def payload(self):
        payload = {'error': self.code, 'message': self.message, 'location': self.location}
        payload.update(self.details)
        return payload
