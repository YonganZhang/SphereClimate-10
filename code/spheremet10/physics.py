"""Versioned physical bounds for generated interior slots."""
import torch

DAYTIME_COSINE = 0.05
SOLAR_CONSTANT = 1361.0
PROJECTION_VERSION = "solar-bounds-v2"


def solar_upper(clear, channel):
    factor = (1.5, 1.4, 1.0)[channel]
    return (clear * factor).clamp(0, SOLAR_CONSTANT)


def project_channel(values, clear, cosine, channel):
    if channel < 3:
        return torch.where(cosine > 0, torch.minimum(values.clamp_min(0), solar_upper(clear, channel)), 0.)
    if channel == 3:
        return values.clamp_min(0)
    bounds = {6: (-95, 65), 7: (0, 100), 8: (450, 1100)}
    return values.clamp(*bounds[channel]) if channel in bounds else values


def project(values, clear, cosine):
    return torch.stack([
        project_channel(values[..., channel], clear[..., min(channel, 2)], cosine, channel)
        for channel in range(values.shape[-1])
    ], dim=-1)
