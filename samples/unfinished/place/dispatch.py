def send(queue, priority):
    queue.accept(priority)


class DispatchQueue:
    def __init__(self):
        self.pending = []

    def accept(self, priority):
        self.pending.append(priority)
