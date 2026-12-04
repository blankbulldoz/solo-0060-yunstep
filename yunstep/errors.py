class Problem(ValueError):
    def __init__(self, code, message, location='', status=422, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.location = location
        self.status = status
        self.details = details

    def payload(self):
        result = {'error': self.code, 'message': self.message, 'location': self.location}
        if self.details is not None:
            result['details'] = self.details
        return result
