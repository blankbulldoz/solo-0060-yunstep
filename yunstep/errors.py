class Problem(ValueError):
    def __init__(self, code, message, location='', status=422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.location = location
        self.status = status

    def payload(self):
        return {'error': self.code, 'message': self.message, 'location': self.location}
