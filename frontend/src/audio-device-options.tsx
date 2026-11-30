import { useLocale } from "./i18n";
import type { DeviceSelection } from "./types";

function deviceName(device: Record<string, any>) {
  const rate = device.default_sample_rate;
  // The inventory reports a default rate, not a complete list of supported rates.
  const sampleRate =
    typeof rate === "number" && Number.isFinite(rate) && rate > 0
      ? ` · ${Number((rate / 1000).toFixed(3))} kHz`
      : "";
  return `${device.name}${sampleRate} · ${device.host_api}`;
}

export function AudioDeviceOptions({
  devices,
  direction,
  selected,
  showAll = false,
}: {
  devices: Record<string, any>[];
  direction: "input" | "output";
  selected?: DeviceSelection;
  showAll?: boolean;
}) {
  const { t } = useLocale();
  const available = devices.filter(
    (device) => device[direction + "_channels"] > 0,
  );
  const visible = available.filter(
    (device) => showAll || /\bWASAPI\b/i.test(device.host_api || ""),
  );
  // Keep a saved non-WASAPI selection visible as the current value without
  // adding it to the dropdown or silently changing the underlying route.
  const retained = available.find(
    (device) => device.id === selected && !visible.includes(device),
  );
  return (
    <>
      {selected != null &&
        !available.some((device) => device.id === selected) && (
          <option value={selected} disabled>
            {t("audioDeviceUnavailable")}
          </option>
        )}
      {retained && (
        <option hidden value={retained.id}>
          {deviceName(retained)}
        </option>
      )}
      {visible.map((device) => (
        <option
          key={device.index ?? device.id}
          value={device.id}
          disabled={device.selectable === false}
        >
          {deviceName(device)}
          {device.selectable === false ? ` · ${t("deviceAmbiguous")}` : ""}
        </option>
      ))}
    </>
  );
}
