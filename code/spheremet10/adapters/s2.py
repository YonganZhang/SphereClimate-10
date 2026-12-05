"""Task-specific DLinear and TimesNet adaptations using the shared grid."""
import torch
from torch import nn
from torch.nn import functional as F


class DLinear(nn.Module):
    def __init__(self, length):
        super().__init__()
        self.trend = nn.Linear(length, 5)
        self.seasonal = nn.Linear(length, 5)

    def forward(self, values, mask):
        series = values.transpose(1, 2)
        valid = mask.transpose(1, 2).to(series)
        trend = F.avg_pool1d(series, 13, stride=1, padding=6)
        count = F.avg_pool1d(valid, 13, stride=1, padding=6)
        trend = trend / count.clamp_min(1 / 13)
        seasonal = (series - trend) * valid
        return (self.trend(trend) + self.seasonal(seasonal)).transpose(1, 2)


class TimesNet(nn.Module):
    """Per-window spectral period selection and convolution in period grids."""
    def __init__(self, length, width=24):
        super().__init__()
        self.length = length
        self.embedding = nn.Linear(18, width)
        self.convolutions = nn.ModuleList(nn.Conv2d(width, width, kernel, padding=kernel//2)
                                          for kernel in (1, 3, 5))
        self.output = nn.Linear(width, 9)
        self.center = (length - 7) // 2 + 1
        self.periods = (6, 12, 18, 24, 36, 48)

    def forward(self, values, mask):
        latent = self.embedding(torch.cat((values, mask.to(values)), dim=-1))
        spectrum = torch.fft.rfft(latent, dim=1).abs().mean(dim=2)
        frequencies = [max(1, round(self.length / period)) for period in self.periods]
        weights = spectrum[:, frequencies].softmax(dim=1)
        branches = []
        for period in self.periods:
            padded = F.pad(latent.transpose(1, 2), (0, -self.length % period))
            folded = padded.reshape(*padded.shape[:2], -1, period)
            update = sum(block(folded) for block in self.convolutions) / len(self.convolutions)
            branches.append(update.flatten(2)[:, :, :self.length].transpose(1, 2))
        combined = latent + F.gelu((torch.stack(branches, dim=1) * weights[:, :, None, None]).sum(dim=1))
        return self.output(combined[:, self.center:self.center+5])
