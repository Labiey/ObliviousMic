import {
  createContext,
  useContext,
  useState,
  useEffect,
  type ReactNode,
} from "react";
import { languageCatalogs, translate } from "./translations";
type Locale = {
  language: string;
  confirmed: boolean;
  choose: (language: string) => void;
  t: (key: string, variables?: Record<string, unknown>) => string;
};
const Context = createContext<Locale>({
  language: "zh-CN",
  confirmed: false,
  choose: () => {},
  t: (key) => key,
});
export function I18nProvider({ children }: { children: ReactNode }) {
  const saved = localStorage.getItem("obmic.language");
  const [language, setLanguage] = useState(
    saved && languageCatalogs[saved] ? saved : "zh-CN",
  );
  const [confirmed, setConfirmed] = useState(
    Boolean(saved && languageCatalogs[saved]),
  );
  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);
  function choose(value: string) {
    if (!languageCatalogs[value]) return;
    setLanguage(value);
    setConfirmed(true);
    localStorage.setItem("obmic.language", value);
  }
  return (
    <Context.Provider
      value={{
        language,
        confirmed,
        choose,
        t: (key, variables) => translate(language, key, variables),
      }}
    >
      {children}
    </Context.Provider>
  );
}
export const useLocale = () => useContext(Context);
