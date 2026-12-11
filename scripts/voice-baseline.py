#!/usr/bin/env python3
"""Read-only macOS preflight. Exit 2 unless the host is stable enough to benchmark."""
import argparse
import json
import platform
import re
import subprocess
import time


def capture(command: str, *args: str) -> str:
    return subprocess.run([command, *args], capture_output=True, text=True, check=True, timeout=3).stdout


def sample(owned: list[int]) -> dict:
    pressure, swap = capture('/usr/sbin/sysctl', '-n', 'kern.memorystatus_vm_pressure_level', 'vm.swapusage').splitlines()
    used = re.search(r'\bused\s*=\s*([0-9.]+)([KMG])\b', swap)
    if used is None:
        raise ValueError('Cannot read swap usage')
    counters = capture('/usr/bin/vm_stat')
    page_size = int(re.search(r'page size of (\d+) bytes', counters)[1])
    stats = {name: int(count) for name, count in re.findall(r'^(Pageouts|Swapins|Swapouts):\s*(\d+)\.', counters, re.M)}
    if len(stats) != 3:
        raise ValueError('Cannot read paging counters')
    rss = {}
    if owned:
        for line in capture('/bin/ps', '-o', 'pid=,rss=', '-p', ','.join(map(str, owned))).splitlines():
            pid, kib = map(int, line.split())
            rss[pid] = kib
        if set(rss) != set(owned):
            raise ValueError('An owned process exited during sampling')
    return dict(monotonic_s=round(time.monotonic(), 3), pressure=int(pressure),
                swap_used_mib=float(used[1]) * {'K': 1/1024, 'M': 1, 'G': 1024}[used[2]],
                swap_out_bytes=stats['Swapouts'] * page_size, swap_in_bytes=stats['Swapins'] * page_size,
                page_out_bytes=stats['Pageouts'] * page_size, owned_rss_kib=rss)


def stable(samples: list[dict]) -> bool:
    if len(samples) != 5 or any(row['pressure'] != 1 for row in samples):
        return False
    used = [row['swap_used_mib'] for row in samples]
    return max(used) - min(used) <= 64 and all(
        0 <= samples[-1][counter] - samples[0][counter] <= 64 * 1024**2
        for counter in ('swap_out_bytes', 'swap_in_bytes', 'page_out_bytes'))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--owned-pid', action='append', type=int, default=[],
                        help='Record RSS for an explicitly identified owned fixture process (repeatable)')
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ('Darwin', 'arm64') or any(p <= 0 for p in args.owned_pid):
        parser.error('Apple Silicon macOS and positive fixture PIDs required')
    try:
        print(json.dumps(dict(machine=capture('/usr/sbin/sysctl', '-n', 'hw.model').strip(),
                              memory_bytes=int(capture('/usr/sbin/sysctl', '-n', 'hw.memsize')),
                              os_release=platform.release(), pids=args.owned_pid)), flush=True)
        samples = []
        for i in range(5):
            if i:
                time.sleep(5)
            samples.append(sample(args.owned_pid))
            print(json.dumps(samples[-1]), flush=True)
        healthy = stable(samples)
        print(json.dumps(dict(baseline='stable' if healthy else 'blocked', samples=len(samples))), flush=True)
        return 0 if healthy else 2
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        print(json.dumps(dict(baseline='unavailable')), flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
