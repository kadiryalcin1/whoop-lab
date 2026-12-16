"""Komut satırı: whoop-lab [serve|login|sync|status|demo|wrapped]"""

from __future__ import annotations

import argparse
import json
import os
import sys


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="whoop-lab", description="WHOOP verisi için Claude MCP sunucusu")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("serve", help="MCP sunucusunu başlat (Claude bunu çağırır; varsayılan)")
    sub.add_parser("login", help="Tarayıcıda WHOOP hesabına bağlan")
    s = sub.add_parser("sync", help="WHOOP verisini indir")
    s.add_argument("--days", type=int, default=None)
    sub.add_parser("status", help="Durumu göster")
    sub.add_parser("demo", help="Demo verisiyle dene (gerçek hesap gerekmez)")
    w = sub.add_parser("wrapped", help="Wrapped kartlarını üret")
    w.add_argument("--period", default="yil", choices=["yil", "30gun"])
    w.add_argument("--year", type=int, default=None)
    args = p.parse_args(argv)

    if args.cmd == "demo":
        os.environ["WHOOP_LAB_DEMO"] = "1"
    from . import auth, client, server, wrapped

    def show(obj):
        print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))

    if args.cmd in (None, "serve"):
        server.main()
    elif args.cmd == "login":
        tok = auth.login()
        print(f"Bağlandı. Yetkiler: {tok.get('scope')}")
        print("Şimdi `whoop-lab sync` ile verini indir.")
    elif args.cmd == "sync":
        show(client.sync(args.days))
    elif args.cmd == "status":
        show(server.status())
    elif args.cmd == "demo":
        from . import demo, insights

        show(demo.ensure_demo_data(force=True))
        show({"trend": insights.trend_report(30)["son7_vs_kisisel_baz"]})
        print("\nDemo hazır. Claude Desktop ayarında WHOOP_LAB_DEMO=1 ile kullanabilirsin.")
    elif args.cmd == "wrapped":
        show(wrapped.generate(args.period, args.year)["dosya"])
    else:
        p.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
