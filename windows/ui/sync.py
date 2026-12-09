"""Compte Google facultatif : connexion, synchronisation en arrière-plan, restauration."""
import queue
import threading

import cloud
from .widgets import *  # noqa: F401,F403


class SyncMixin:
    def build_google(self, parent):
        gf = ttk.LabelFrame(parent, text=" Compte Google (facultatif) : sauvegarde et plusieurs appareils ", padding=8)
        gf.pack(side="left", anchor="n", fill="x", expand=True)
        ttk.Label(gf, text="Le logiciel fonctionne toujours sans Internet. Connectez un compte Google pour sauvegarder\n"
                           "vos données et retrouver la même boutique sur plusieurs appareils (même compte partout).",
                  justify="left", foreground="#5D6D7E").pack(anchor="w")
        self.lbl_google = ttk.Label(gf, text="", font=("Arial", 10, "bold"), wraplength=460, justify="left")
        self.lbl_google.pack(anchor="w", pady=(6, 0))
        self.lbl_sync = ttk.Label(gf, text="", foreground="#5D6D7E", wraplength=460, justify="left")
        self.lbl_sync.pack(anchor="w", pady=(0, 4))
        b = ttk.Frame(gf)
        b.pack(anchor="w")
        self.b_connect = bouton(b, "SE CONNECTER AVEC GOOGLE", self.google_connecter, BLEU, width=28)
        self.b_sync = bouton(b, "SYNCHRONISER MAINTENANT", self.sync_manuel, VERT, width=28)
        self.b_restore = bouton(b, "RESTAURER DEPUIS GOOGLE", self.google_restaurer, ORANGE, width=28)
        self.b_out = bouton(b, "SE DÉCONNECTER", self.google_deconnecter, GRIS, width=28)
        self.v_auto = tk.BooleanVar(value=True)
        self.c_auto = ttk.Checkbutton(gf, text="Synchroniser automatiquement (au démarrage, toutes les 5 minutes, à la fermeture)",
                                      variable=self.v_auto, command=self.google_auto)
        self.maj_google()

    def maj_google(self):
        if not hasattr(self, "lbl_google"):
            return
        for w in (self.b_connect, self.b_sync, self.b_restore, self.b_out, self.c_auto):
            w.pack_forget()
        if cloud.is_signed_in():
            st = cloud.load_state()
            self.lbl_google.config(text=f"Connecté : {st.get('email', '')}")
            self.lbl_sync.config(text=("Dernière synchronisation : " + st["last_sync"]) if st.get("last_sync") else "Pas encore synchronisé.")
            self.v_auto.set(bool(st.get("auto", True)))
            self.b_sync.pack(side="left", padx=(0, 4), pady=2)
            self.b_restore.pack(side="left", padx=(0, 4), pady=2)
            self.b_out.pack(side="left", pady=2)
            self.c_auto.pack(anchor="w", pady=(4, 0))
            if self.sync_busy:
                self.b_sync.config(state="disabled")
        else:
            self.lbl_google.config(text="Non connecté (mode hors connexion).")
            self.lbl_sync.config(text="")
            self.b_connect.pack(side="left", pady=2)
            self.b_connect.config(state="disabled" if self.sync_busy else "normal")
        try:
            self.titre()
        except StockError:
            pass

    def google_auto(self):
        if cloud.is_signed_in():
            cloud.update_state(auto=bool(self.v_auto.get()))

    def google_connecter(self):
        if self.sync_busy:
            return
        if not cloud.is_configured():
            return messagebox.showinfo("Compte Google", "La connexion Google n'est pas disponible dans cette copie du logiciel "
                                       "(fichier google_config.json absent, voir LISEZMOI_GOOGLE.txt).\n\n"
                                       "Le logiciel continue de fonctionner normalement hors connexion.", parent=self)
        self.sync_busy = True
        self.lbl_sync.config(text="Une page de connexion Google s'ouvre dans votre navigateur Internet…")
        self.maj_google()

        def travail():
            try:
                self.sync_q.put(("connecte", cloud.sign_in()))
            except StockError as e:
                self.sync_q.put(("erreur", str(e), False))
            except Exception as e:  # noqa
                self.sync_q.put(("erreur", f"Connexion impossible : {e}", False))
        threading.Thread(target=travail, daemon=True).start()

    @gerant
    def google_deconnecter(self):
        """Se déconnecter de Google"""
        if self.sync_busy:
            return
        if messagebox.askyesno("Compte Google", "Se déconnecter de Google ?\n\nVos données restent sur cet appareil et sur votre Google Drive "
                               "(espace caché du logiciel). La synchronisation s'arrête sur cet appareil.", parent=self):
            cloud.sign_out()
            self.db.audit("Compte Google déconnecté")
            self.maj_google()

    def sync_manuel(self):
        self.sync_lancer(silencieux=False)

    def sync_periodique(self):
        try:
            if cloud.is_signed_in() and cloud.load_state().get("auto", True) and self.grab_current() is None:
                self.sync_lancer(silencieux=True)
        finally:
            self.after(300000, self.sync_periodique)

    @ecriture
    @gerant
    def google_restaurer(self):
        """Restaurer depuis Google"""
        if messagebox.askyesno("Restaurer depuis Google", "Remplacer les données de CET appareil par la sauvegarde de Google Drive ?\n\n"
                               "Une sauvegarde locale est faite juste avant.", parent=self, icon="warning"):
            self.sync_lancer(silencieux=False, restaurer=True)

    def sync_lancer(self, silencieux=True, restaurer=False, apres=None):
        """Étape 1 en arrière-plan : téléchargement. La fusion se fait ici (thread principal), puis l'envoi en arrière-plan."""
        if apres:
            self.sync_apres = apres
        if self.sync_busy:
            return
        if not cloud.is_signed_in() or not self.peut_ecrire(silencieux=True):
            self.sync_fin()
            return
        self.sync_busy = True
        self.sync_ctx = (silencieux, restaurer)
        self.lbl_sync.config(text="Synchronisation en cours…")
        self.maj_google()

        def travail():
            try:
                self.sync_q.put(("recu", cloud.pull()))
            except StockError as e:
                self.sync_q.put(("erreur", str(e), silencieux))
            except Exception as e:  # noqa
                self.sync_q.put(("erreur", f"Synchronisation impossible : {e}", silencieux))
        threading.Thread(target=travail, daemon=True).start()

    def sync_fin(self):
        self.sync_busy = False
        a, self.sync_apres = self.sync_apres, None
        if a:
            a()

    def sync_poll(self):
        try:
            while True:
                try:
                    msg = self.sync_q.get_nowait()
                except queue.Empty:
                    break
                self.sync_message(msg)
        finally:
            self.after(150, self.sync_poll)

    def sync_message(self, msg):
        kind = msg[0]
        silencieux, restaurer = getattr(self, "sync_ctx", (True, False))
        if kind == "connecte":
            self.sync_busy = False
            self.maj_google()
            messagebox.showinfo("Compte Google", f"Connecté : {msg[1]}\n\nLes données vont maintenant être synchronisées avec ce compte.", parent=self)
            self.sync_lancer(silencieux=False)
        elif kind == "recu":
            remote = msg[1]
            try:
                if restaurer and remote is None:
                    raise StockError("Aucune sauvegarde n'a été trouvée sur ce compte Google.")
                stats = None
                if remote is not None:
                    if restaurer or self.db.will_replace(remote):
                        if not restaurer and not messagebox.askyesno(
                                "Synchronisation", "Les données ont été effacées sur un autre appareil.\nEffacer aussi les données de cet appareil "
                                "(une sauvegarde locale est faite avant) ?", parent=self, icon="warning"):
                            return self.sync_erreur("Synchronisation suspendue (effacement non accepté).", True)
                        self.db.backup()
                    stats = self.db.merge_snapshot(remote, replace=restaurer)
                snap = self.db.export_snapshot()
            except StockError as e:
                return self.sync_erreur(str(e), silencieux)
            self.sync_stats = stats

            def envoi():
                try:
                    self.sync_q.put(("envoye", cloud.push(snap)))
                except StockError as e:
                    self.sync_q.put(("erreur", str(e), silencieux))
                except Exception as e:  # noqa
                    self.sync_q.put(("erreur", f"Synchronisation impossible : {e}", silencieux))
            threading.Thread(target=envoi, daemon=True).start()
        elif kind == "envoye":
            self.sync_busy = False
            st = getattr(self, "sync_stats", None) or {}
            self.refresh()
            self.maj_google()
            if not silencieux or st.get("renamed"):
                n = sum(st.get(k, 0) for k in ("products", "movements", "invoices", "payments", "credit_notes", "supplier_payments"))
                txt = "Synchronisation terminée" + (f" ({n} élément(s) reçu(s) des autres appareils)." if n else ".")
                if st.get("skipped"):
                    txt = "Ce compte contient une version plus ancienne (avant un effacement total) : elle a été ignorée."
                if st.get("renamed"):
                    txt += "\n\nNuméros modifiés car deux appareils avaient créé le même numéro :\n" + "\n".join(
                        f"  {a}  →  {b}" for a, b in st["renamed"][:10])
                messagebox.showinfo("Compte Google", txt, parent=self)
            self.sync_fin()
        elif kind == "erreur":
            self.sync_erreur(msg[1], msg[2])

    def sync_erreur(self, texte, silencieux):
        self.sync_busy = False
        self.maj_google()
        self.lbl_sync.config(text="Dernière tentative échouée : " + texte.split("\n")[0])
        if not silencieux:
            messagebox.showwarning("Compte Google", texte, parent=self)
        self.sync_fin()

