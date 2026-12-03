import { CircleCheck, TriangleAlert, Github } from "lucide-react";
import {
  useEffect,
  useState,
  type CSSProperties,
  type SyntheticEvent,
} from "react";
import { createPortal } from "react-dom";
import { useLocale } from "./i18n";

export type InstallationHint = {
  direct: boolean | null;
  framework_supported: boolean;
  framework: { min: string; max_exclusive: string };
  repository_url: string | null;
  automatic_dependencies?: boolean;
  local?: { ready: boolean; reasons: string[]; missing_dependencies: string[] };
};

export function installationMessages(hint?: InstallationHint): string[] {
  if (hint?.local) {
    const messages = [
      hint.local.ready ? "moduleEnvironmentReady" : "moduleEnvironmentPending",
    ];
    for (const reason of hint.local.reasons) {
      messages.push(
        {
          dependencies: "moduleEnvironmentDependencies",
          resources: "moduleEnvironmentResources",
          initialization: "moduleEnvironmentInitialization",
          configuration: "moduleEnvironmentConfiguration",
          unavailable: "moduleEnvironmentUnavailable",
        }[reason] || "moduleEnvironmentUnavailable",
      );
    }
    if (!hint.framework_supported) messages.push("moduleFrameworkWarning");
    messages.push("moduleEnvironmentScope");
    return messages;
  }
  const messages = [
    hint?.direct === true
      ? "moduleAuthorDirect"
      : hint?.direct === false
        ? "moduleAuthorPreparation"
        : "moduleAuthorUndeclared",
  ];
  if (hint && !hint.framework_supported)
    messages.push("moduleFrameworkWarning");
  messages.push("moduleDeclarationOnly");
  if (hint?.automatic_dependencies)
    messages.push("moduleAutomaticDependencies");
  else if (hint?.direct !== true)
    messages.push("modulePreparationInstructions");
  return messages;
}

export function githubRepository(value?: string | null): string | null {
  return value &&
    /^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\/?$/.test(value)
    ? value
    : null;
}

export function ModuleInstallDetails({
  code,
  details,
}: {
  code?: string;
  details?: {
    missing_dependencies?: string[];
    python_version?: string;
    requires_python?: string;
    conflicts?: { name: string; installed: string; required: string }[];
    repository_url?: string | null;
  };
}) {
  const { t } = useLocale();
  if (code === "module_dependency_conflict" && details?.conflicts?.length) {
    return (
      <ul className="catalog-card-warning">
        {details.conflicts.map(({ name, installed, required }) => (
          <li key={name}>
            {installed
              ? t("moduleDependencyVersion", { name, installed, required })
              : t("moduleDependencyImportConflict", { name })}
          </li>
        ))}
      </ul>
    );
  }
  if (code === "module_python_incompatible" && details?.requires_python) {
    return (
      <p className="catalog-card-warning">
        {t("modulePythonVersion", {
          version: details.python_version || "?",
          required: details.requires_python,
        })}
      </p>
    );
  }
  if (!details?.missing_dependencies?.length) return null;
  const repository = githubRepository(details.repository_url);
  return (
    <p className="catalog-card-warning">
      {t(
        code === "module_python_bundle_incomplete"
          ? "moduleBundledPythonMissingDependencies"
          : "moduleMissingPythonDependencies",
        {
          version: details.python_version || "?",
          dependencies: details.missing_dependencies.join(", "),
        },
      )}
      {repository && (
        <>
          {" "}
          <a href={repository} target="_blank" rel="noopener noreferrer">
            {t("moduleOpenRepository")}
          </a>
        </>
      )}
    </p>
  );
}

export function ModuleInstallationInfo({ hint }: { hint?: InstallationHint }) {
  const { t } = useLocale();
  const [position, setPosition] = useState<CSSProperties | null>(null);
  useEffect(() => {
    if (!position) return;
    const hide = () => setPosition(null);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, [position]);
  function show(event: SyntheticEvent<HTMLElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    const width = Math.min(340, window.innerWidth - 32);
    setPosition({
      left: Math.max(16, Math.min(rect.left, window.innerWidth - width - 16)),
      ...(rect.top > window.innerHeight / 2
        ? { bottom: window.innerHeight - rect.top + 8 }
        : { top: rect.bottom + 8 }),
    });
  }
  const direct =
    (hint?.local ? hint.local.ready : hint?.direct === true) &&
    hint?.framework_supported;
  const message = installationMessages(hint)
    .map((key) =>
      t(key, {
        min: hint?.framework.min || "?",
        max: hint?.framework.max_exclusive || "?",
        dependencies: hint?.local?.missing_dependencies.join(", ") || "",
      }),
    )
    .join("\n");
  const repository = githubRepository(hint?.repository_url);
  const Icon = direct ? CircleCheck : TriangleAlert;
  return (
    <span className="module-installation-info">
      <span
        className={`module-author-status ${direct ? "direct" : "preparation"}`}
        role="img"
        aria-label={message}
        tabIndex={0}
        onMouseEnter={show}
        onMouseLeave={() => setPosition(null)}
        onFocus={show}
        onBlur={() => setPosition(null)}
      >
        <Icon size={19} aria-hidden="true" />
      </span>
      {position &&
        createPortal(
          <span
            className="module-author-tooltip"
            style={position}
            aria-hidden="true"
          >
            {message}
          </span>,
          document.body,
        )}
      {repository && (
        <a
          className="module-repository-link"
          href={repository}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={t("moduleOpenRepository")}
          title={t("moduleOpenRepository")}
        >
          <Github size={19} aria-hidden="true" />
        </a>
      )}
    </span>
  );
}
