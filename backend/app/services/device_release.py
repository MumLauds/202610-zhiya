"""Deployment route registration policy, separate from actual device authority.

A requires a distinct release acknowledgement plus existing configuration.
The durable A gate still controls every action. B is intentionally sealed:
there is no outbound enable flag, route or supplier adapter in this release.
"""
import os

from app.services.device_auth import DeviceConfig


def approved_a_route_registration():
    return (os.getenv("ZHIYA_DEVICE_A_RELEASE_APPROVED","")=="true"
            and DeviceConfig.from_env().usable)
