"""Recognize client notices that block the Dot Abyss startup screen."""


def server_maintenance_visible(ui, frame):
    """Match the maintenance notice without relying on the variable end time."""
    return bool(
        ui.find_bright("client_maintenance_body", frame, region=(395, 390, 490, 90), threshold=.90)
        and ui.find("client_maintenance_title", frame, region=(335, 190, 410, 130), threshold=.90)
    )
