"""Keep the original position-correction prompt visible on the Android web clock."""


def install(server):
    original_event = server._clock_event
    clock = next(cls for cls in vars(server).values()
                 if isinstance(cls, type) and cls.__module__ == server.__name__
                 and "display_text_on_clock" in vars(cls) and "_display_time" in vars(cls))
    original_text = clock.display_text_on_clock

    def project(shared, event):
        pending = shared.get("android_position_pending")
        if pending is None:
            return event
        if not pending():
            shared.pop("android_position_prompt", None)
        prompt = shared.get("android_position_prompt")
        if prompt and not event["menu_active"] and not event.get("game_result"):
            return {**event, "msg": prompt, "position_correction": True}
        return event

    def clock_event(shared, text, running=False, game_result=False):
        return project(shared, original_event(shared, text, running, game_result))

    def display_text(self, message):
        if self.get_name() in message.devs:
            kind = getattr(message, "android_position_prompt", None)
            if kind == "done":
                self.shared.pop("android_position_prompt", None)
            elif kind == "pending":
                self.shared["android_position_prompt"] = message.web_text or message.large_text
        return original_text(self, message)

    server._clock_event = clock_event
    server._android_position_clock_event = project
    clock.display_text_on_clock = display_text
