"""SVG theme decorations cannot become script, remote loads or embedded images."""

import pytest

from obliviousmic.web.service import WebService
from obliviousmic.web.themes import ThemeManager
from tests.web.test_api import client, login
from tests.web.test_themes import package

PREFIX = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
SAFE = (
    PREFIX
    + '<g fill="#c5a05a" transform="translate(1 2)">'
    + ('<path d="M0 0h50v1H0z"/><ellipse cx="20" cy="10" rx="3" ry="2"/></g></svg>')
)


def test_passive_geometry_installs_is_served_as_svg_and_retains_integrity_checks(tmp_path):
    service = WebService(tmp_path)
    service.themes.install(
        package(
            'body { background: url("assets/score.svg"); }',
            **{"assets/score.svg": SAFE},
        )
    )
    assert "/api/v1/themes/test-theme/1.0.0/assets/score.svg" in service.themes.stylesheet(
        "test-theme", "1.0.0"
    )
    with client(service) as c:
        login(c)
        response = c.get("/api/v1/themes/test-theme/1.0.0/assets/score.svg")
        assert response.status_code == 200 and response.text == SAFE
        assert response.headers["content-type"].startswith("image/svg+xml")
        assert response.headers["content-security-policy"] == "default-src 'none'; sandbox"
        assert response.headers["x-content-type-options"] == "nosniff"
        path = service.themes.path("test-theme", "1.0.0", "assets/score.svg")
        path.write_text(SAFE.replace("#c5a05a", "#ffffff"), "utf-8")
        with pytest.raises(ValueError, match="integrity"):
            service.themes.path("test-theme", "1.0.0", "assets/score.svg")


@pytest.mark.parametrize(
    "source",
    [
        PREFIX + "<script>alert(1)</script></svg>",
        PREFIX + '<foreignObject><iframe src="https://example.com"/></foreignObject></svg>',
        PREFIX + '<image href="https://example.com/a.png"/></svg>',
        PREFIX + '<image href="data:image/png;base64,abcd"/></svg>',
        PREFIX + '<use href="https://example.com/a.svg#x"/></svg>',
        PREFIX + '<a href="javascript:alert(1)"><path d="M0 0h1"/></a></svg>',
        PREFIX + '<animate attributeName="width" values="1;2"/></svg>',
        PREFIX + "<style>path{fill:url(https://example.com)}</style></svg>",
        PREFIX + '<g onload="alert(1)"/></svg>',
        PREFIX + '<path style="fill:red" d="M0 0h1"/></svg>',
        PREFIX + '<path fill="url(https://example.com/a)" d="M0 0h1"/></svg>',
        '<?xml-stylesheet href="https://example.com/a.css"?>' + SAFE,
        '<!DOCTYPE svg [<!ENTITY secret SYSTEM "file:///etc/passwd">]>' + SAFE,
        '<svg xmlns="https://example.com"><path d="M0 0"/></svg>',
        PREFIX + '<path d="M0 0h1e100"/></svg>',
        PREFIX + '<g opacity="2"/></svg>',
        PREFIX + '<g transform="translate(url(https://example.com))"/></svg>',
        PREFIX
        + '<svg xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="https://example.com"/></svg>',
        PREFIX + '<path d="M0 0h1"/>' * 2049 + "</svg>",
        PREFIX + " " * (256 * 1024) + "</svg>",
    ],
    ids=[f"unsafe-{index}" for index in range(20)],
)
def test_svg_active_or_unbounded_content_is_rejected_before_install(tmp_path, source):
    manager = ThemeManager(tmp_path)
    before = manager.records()
    with pytest.raises(ValueError):
        manager.install(package(**{"assets/score.svg": source}))
    assert manager.records() == before
    assert not (manager.root / "test-theme").exists()
