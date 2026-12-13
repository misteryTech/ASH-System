from .backup import maybe_start_auto_backup


class AutoBackupMiddleware:
    """Starts the automatic daily backup (if switched on in Administration >
    Backup) after a response, so no page waits for it. The check itself runs
    at most every 10 minutes."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not request.path.startswith(("/static/", "/media/")):
            maybe_start_auto_backup()
        return response
