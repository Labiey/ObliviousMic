import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { Settings2 } from "lucide-react";
import { ApplicationAudioSettings } from "./application-audio";
import { Fields } from "./forms";
import { endpointRole, type GraphNode } from "./graph";
import { useLocale } from "./i18n";
import { SoundboardSettings } from "./soundboard";
import { textEndpointSchema } from "./text-endpoint-settings";
import type { Metrics } from "./types";

export type NodeParameterLayout = (
  editor: ReactNode,
  quickEditor?: ReactNode,
) => ReactNode;

export function NodeParameters({
  nodeId,
  quickTarget,
  children,
}: {
  nodeId?: string;
  quickTarget: HTMLDivElement | null;
  children: (layout: NodeParameterLayout) => ReactNode;
}) {
  const { t } = useLocale();
  // The selected editor owns its draft and save state for both views.
  return children((editor, quickEditor = editor) => (
    <>
      <section className="panel quick-parameters">
        <div className="panel-top">
          <div>
            <Settings2 size={17} />
            <strong>{t("quickParameters")}</strong>
          </div>
          <span className="muted">{nodeId || t("chooseNode")}</span>
        </div>
        <div className="quick-body">{editor}</div>
      </section>
      {quickTarget && createPortal(quickEditor, quickTarget)}
    </>
  ));
}

export function NodeEndpointParameters({
  node,
  graphId,
  metrics,
  edit,
  remove,
  layout,
  deviceControl,
}: {
  node?: GraphNode;
  graphId: string;
  metrics: Metrics | null;
  edit: (values: Record<string, unknown>) => void;
  remove: () => void;
  layout: NodeParameterLayout;
  deviceControl?: ReactNode;
}) {
  const { t } = useLocale();
  const role = node && endpointRole(node.type);
  if (!node || !role)
    return layout(
      <p className="muted">{t(node ? "endpointHint" : "chooseNode")}</p>,
    );

  const roleLabel = t(role.label);
  const textSchema = textEndpointSchema(node.type);
  const schema =
    textSchema ||
    (role.direction === "inputs" && role.kind === "audio"
      ? {
          properties: {
            sample_rate: {
              type: "integer",
              default: 16000,
              minimum: 8000,
              maximum: 192000,
            },
            channels: {
              type: "integer",
              default: 1,
              minimum: 1,
              maximum: 8,
            },
          },
        }
      : null);
  const values = node.settings || {};
  function editor(controls?: ReactNode, quick = false) {
    return (
      <>
        <p className="muted">{roleLabel}</p>
        {controls}
        {textSchema && <p className="muted">{t("textOverlaySettingsHint")}</p>}
        {schema && (
          <Fields
            schema={schema}
            values={values}
            set={edit}
            profiles={[]}
            assets={[]}
            compact={quick}
          />
        )}
        {!quick && (
          <button type="button" className="text danger" onClick={remove}>
            {t("deleteNode")}
          </button>
        )}
      </>
    );
  }
  const showControls: NodeParameterLayout = (controls, quick = controls) =>
    layout(editor(controls), editor(quick, true));

  if (node.type === "core.app_capture") {
    const session = metrics?.endpoint_devices;
    const status = session?.applications?.[node.id];
    return (
      <ApplicationAudioSettings
        key={node.id}
        values={values}
        set={edit}
        layout={showControls}
        live={
          session?.state === "running" && session.graph_id === graphId && status
            ? { endpoint: node.id, graphId, status }
            : undefined
        }
      />
    );
  }
  if (node.type === "core.soundboard")
    return <SoundboardSettings key={node.id} layout={showControls} />;
  return showControls(deviceControl);
}
