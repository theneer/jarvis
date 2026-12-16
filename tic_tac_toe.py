"""A simple two-player tic-tac-toe game using tkinter."""

import tkinter as tk
from tkinter import messagebox

EMPTY = ""
PLAYERS = ("X", "O")
WIN_LINES = (
    (0, 1, 2), (3, 4, 5), (6, 7, 8),
    (0, 3, 6), (1, 4, 7), (2, 5, 8),
    (0, 4, 8), (2, 4, 6),
)


class TicTacToe:
    def __init__(self, root):
        self.root = root
        self.root.title("Tic-Tac-Toe")
        self.root.resizable(False, False)

        self.board = [EMPTY] * 9
        self.current = PLAYERS[0]
        self.game_over = False

        self.status = tk.Label(root, text="X's turn", font=("Arial", 16, "bold"))
        self.status.grid(row=0, column=0, columnspan=3, pady=(8, 4))

        self.buttons = []
        for index in range(9):
            button = tk.Button(
                root,
                text="",
                font=("Arial", 28, "bold"),
                width=4,
                height=2,
                command=lambda i=index: self.play(i),
            )
            button.grid(row=1 + index // 3, column=index % 3, padx=2, pady=2)
            self.buttons.append(button)

        tk.Button(root, text="New Game", command=self.reset).grid(
            row=4, column=0, columnspan=3, pady=8
        )

    def play(self, index):
        if self.game_over or self.board[index] != EMPTY:
            return

        self.board[index] = self.current
        self.buttons[index].config(text=self.current, state="disabled")

        winner = self.winner()
        if winner:
            self.game_over = True
            self.status.config(text=f"{winner} wins!")
            messagebox.showinfo("Game Over", f"{winner} wins!")
            return
        if EMPTY not in self.board:
            self.game_over = True
            self.status.config(text="It's a draw!")
            messagebox.showinfo("Game Over", "It's a draw!")
            return

        self.current = PLAYERS[1] if self.current == PLAYERS[0] else PLAYERS[0]
        self.status.config(text=f"{self.current}'s turn")

    def winner(self):
        for a, b, c in WIN_LINES:
            if self.board[a] and self.board[a] == self.board[b] == self.board[c]:
                return self.board[a]
        return None

    def reset(self):
        self.board = [EMPTY] * 9
        self.current = PLAYERS[0]
        self.game_over = False
        self.status.config(text="X's turn")
        for button in self.buttons:
            button.config(text="", state="normal")


def main():
    root = tk.Tk()
    TicTacToe(root)
    root.mainloop()


if __name__ == "__main__":
    main()
