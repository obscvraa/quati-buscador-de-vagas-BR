"""Desktop selection before Streamlit or any browser is opened."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from quati.local_users import (
    BROWSER_IDS,
    BROWSERS,
    LocalUser,
    base_database_path,
    create_user,
    list_users,
)


def finalize_selection(root: Path, user_id: str, name: str, browser: str) -> tuple[str, str]:
    if browser not in BROWSER_IDS:
        raise ValueError("Selecione um navegador válido.")
    if user_id == "new":
        user = create_user(root, name, browser)
    else:
        user = next((item for item in list_users(root) if item.id == user_id), None)
        if user is None:
            raise ValueError("Usuário não encontrado.")
    return user.id, BROWSER_IDS[browser]


def select_graphical(root: Path, browser_hint: str = "") -> tuple[str, str] | None:
    import tkinter as tk
    from tkinter import messagebox, ttk

    window = tk.Tk()
    window.title("Q.U.A.T.I. — Iniciar")
    window.resizable(False, False)
    users: list[LocalUser] = list(list_users(root))
    # Indices distinguish the special new-user action from arbitrary display names.
    labels = [user.name for user in users] + ["+ Novo usuário"]
    result: tuple[str, str] | None = None
    frame = ttk.Frame(window, padding=24)
    frame.grid(sticky="nsew")
    ttk.Label(frame, text="Q.U.A.T.I.", font=("TkDefaultFont", 18, "bold")).grid(
        row=0, column=0, columnspan=2, sticky="w", pady=(0, 6)
    )
    ttk.Label(frame, text="Selecione o usuário e o navegador antes de iniciar.").grid(
        row=1, column=0, columnspan=2, sticky="w", pady=(0, 18)
    )
    ttk.Label(frame, text="Usuário").grid(row=2, column=0, sticky="w", pady=4)
    choice = ttk.Combobox(frame, values=labels, state="readonly", width=32)
    choice.current(0)
    choice.grid(row=2, column=1, sticky="ew", pady=4)
    name_label = ttk.Label(frame, text="Nome")
    name = ttk.Entry(frame, width=34)
    name_label.grid(row=3, column=0, sticky="w", pady=4)
    name.grid(row=3, column=1, sticky="ew", pady=4)
    ttk.Label(frame, text="Navegador").grid(row=4, column=0, sticky="w", pady=4)
    browser = ttk.Combobox(frame, values=BROWSERS, state="readonly", width=32)
    browser.grid(row=4, column=1, sticky="ew", pady=4)

    def update_user(_event: object = None) -> None:
        index = choice.current()
        if index == len(users):
            name_label.grid()
            name.grid()
            name.focus_set()
            browser.set(BROWSERS[0])
        else:
            name_label.grid_remove()
            name.grid_remove()
            browser.set(users[index].browser)

    def confirm() -> None:
        nonlocal result
        index = choice.current()
        try:
            result = finalize_selection(
                root, "new" if index == len(users) else users[index].id,
                name.get(), browser.get(),
            )
        except (OSError, ValueError) as exc:
            messagebox.showerror("Q.U.A.T.I.", str(exc), parent=window)
            return
        window.destroy()

    choice.bind("<<ComboboxSelected>>", update_user)
    update_user()
    if browser_hint:
        browser.set(next(label for label, value in BROWSER_IDS.items() if value == browser_hint))
    buttons = ttk.Frame(frame)
    buttons.grid(row=5, column=0, columnspan=2, sticky="e", pady=(18, 0))
    ttk.Button(buttons, text="Cancelar", command=window.destroy).pack(side="left", padx=(0, 8))
    ttk.Button(buttons, text="Abrir QUATI", command=confirm).pack(side="left")
    window.bind("<Escape>", lambda _event: window.destroy())
    window.bind("<Return>", lambda _event: confirm())
    window.update_idletasks()
    x = max(0, (window.winfo_screenwidth() - window.winfo_reqwidth()) // 2)
    y = max(0, (window.winfo_screenheight() - window.winfo_reqheight()) // 2)
    window.geometry(f"+{x}+{y}")
    window.lift()
    choice.focus_set()
    window.mainloop()
    return result


def select_terminal(root: Path, browser_hint: str = "") -> tuple[str, str] | None:
    users = list_users(root)
    for index, user in enumerate(users, 1):
        print(f"[{index}] {user.name}", file=sys.stderr)
    print(f"[{len(users) + 1}] Novo usuário | [0] Cancelar", file=sys.stderr)

    def ask(prompt: str) -> str:
        print(prompt, end="", file=sys.stderr, flush=True)
        return input().strip()

    try:
        selected = int(ask("Usuário: "))
        if selected == 0:
            return None
        if not 1 <= selected <= len(users) + 1:
            raise ValueError("Usuário inválido.")
        new = selected == len(users) + 1
        user_id = "new" if new else users[selected - 1].id
        name = ask("Nome: ") if new else ""
        preferred = BROWSERS[0] if new else users[selected - 1].browser
        if browser_hint:
            preferred = next(
                label for label, value in BROWSER_IDS.items() if value == browser_hint
            )
        for index, label in enumerate(BROWSERS, 1):
            print(f"[{index}] {label}", file=sys.stderr)
        answer = ask(f"Navegador [{preferred}]: ")
        index = int(answer) if answer else BROWSERS.index(preferred) + 1
        if not 1 <= index <= len(BROWSERS):
            raise ValueError("Navegador inválido.")
        return finalize_selection(root, user_id, name, BROWSERS[index - 1])
    except (EOFError, KeyboardInterrupt):
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", choices=("", *BROWSER_IDS.values()), default="")
    args = parser.parse_args()
    root = base_database_path().parent
    try:
        try:
            import tkinter as tk
        except ImportError:
            tk = None
        if tk is None:
            if not sys.stdin.isatty():
                raise ValueError("Interface gráfica indisponível; inicie pelo terminal.")
            result = select_terminal(root, args.browser)
        else:
            try:
                result = select_graphical(root, args.browser)
            except tk.TclError:
                if not sys.stdin.isatty():
                    raise ValueError(
                        "Interface gráfica indisponível; inicie pelo terminal."
                    ) from None
                result = select_terminal(root, args.browser)
        if result:
            print(*result, sep="\t")
        return 0
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
