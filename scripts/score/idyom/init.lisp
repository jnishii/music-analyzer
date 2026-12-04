;;;; IDyOM の初期化(T47)
;;;;
;;;; ユーザーの ~/.sbclrc を使わずに、Quicklisp と IDyOM を読み込み、データベースにつなぐ。
;;;;   sbcl --non-interactive --no-userinit --load scripts/score/idyom/init.lisp --load <処理のスクリプト>
;;;;
;;;; 環境変数
;;;;   IDYOM_ENV   Quicklisp と IDyOM を入れたフォルダ(既定 /Users/jun/git/A-Download/idyom-env)。
;;;;               <IDYOM_ENV>/quicklisp/setup.lisp と <IDYOM_ENV>/quicklisp/local-projects/idyom-1.8/ を使う
;;;;   IDYOM_ROOT  IDyOM の作業のフォルダ(*idyom-root*。学習したモデルなどのキャッシュ、data/cache/ の下)。
;;;;               既定は IDYOM_DB と同じフォルダ
;;;;   IDYOM_DB    データベース(SQLite)のファイル(既定 output/idyom/idyom.sqlite。カレントディレクトリから)
;;;;   IDYOM_SQLITE_LIB  libsqlite3 の場所(既定は macOS のもの。見つからなければ Homebrew の sqlite のパスを指す)
;;;;
;;;; IDyOM 本体(GPL-3)はリポジトリに入れない。このファイルは外から読み込むだけ。

(defpackage #:idyom-run (:use #:cl)
  (:export #:getenv-or #:connect #:message))
(in-package #:idyom-run)

(defun getenv-or (name default)
  (let ((v (sb-ext:posix-getenv name)))
    (if (and v (plusp (length v))) v default)))

(defun dir-of (path)
  (namestring (make-pathname :name nil :type nil :defaults (pathname path))))

(defun message (fmt &rest args)
  (fresh-line *error-output*)
  (apply #'format *error-output* fmt args)
  (terpri *error-output*)
  (finish-output *error-output*))

(defparameter cl-user::*idyom-env*
  (let ((d (getenv-or "IDYOM_ENV" "/Users/jun/git/A-Download/idyom-env")))
    (if (char= (char d (1- (length d))) #\/) d (concatenate 'string d "/"))))

(defparameter cl-user::*idyom-db-file*
  (namestring (merge-pathnames (getenv-or "IDYOM_DB" "output/idyom/idyom.sqlite")
                               (truename *default-pathname-defaults*))))

;; IDyOM は読み込みの時に *idyom-root* を見るので、先に決める
(defparameter cl-user::*idyom-root*
  (let ((d (getenv-or "IDYOM_ROOT" (dir-of cl-user::*idyom-db-file*))))
    (namestring (ensure-directories-exist
                 (if (char= (char d (1- (length d))) #\/) d (concatenate 'string d "/"))))))
(defparameter cl-user::*idyom-message-detail-level* 1)

(require "asdf")
;; コンパイルしたファイル(fasl)も IDYOM_ENV の下に置く(~/.cache/common-lisp を使わない)
(funcall (intern "INITIALIZE-OUTPUT-TRANSLATIONS" "ASDF")
         `(:output-translations
           (t (,(concatenate 'string cl-user::*idyom-env* "fasl-cache/") :implementation :**/ :*.*.*))
           :ignore-inherited-configuration))

(let ((setup (concatenate 'string cl-user::*idyom-env* "quicklisp/setup.lisp")))
  (unless (probe-file setup)
    (message "Quicklisp が見つからない: ~A(環境変数 IDYOM_ENV を確かめる)" setup)
    (sb-ext:exit :code 2))
  (load setup))

;; 出力を静かにして読み込む(初回はコンパイルに数分かかる)
(let ((*standard-output* (make-broadcast-stream)))
  (funcall (intern "QUICKLOAD" "QL") "clsql" :silent t)
  (let ((lib (getenv-or "IDYOM_SQLITE_LIB" nil)))
    (when lib
      (funcall (intern "PUSH-LIBRARY-PATH" "CLSQL") (dir-of lib))))
  (funcall (intern "QUICKLOAD" "QL") "idyom" :silent t))

(defun connect (&key (if-exists :old))
  "データベースにつなぐ。ファイルがなければ作る(表は db:initialise-database で作る)"
  (ensure-directories-exist cl-user::*idyom-db-file*)
  (funcall (intern "CONNECT" "CLSQL") (list cl-user::*idyom-db-file*)
           :if-exists if-exists :database-type :sqlite3))

(message "IDyOM ~A を読み込んだ(データベース ~A、作業のフォルダ ~A)"
         (asdf:component-version (asdf:find-system "idyom"))
         cl-user::*idyom-db-file* cl-user::*idyom-root*)

;;; 処理のスクリプトの引数: --end-toplevel-options の後ろの key=value
;;;   sbcl ... --load init.lisp --load analyse.lisp --end-toplevel-options dataset=1 target=cpitch
(defun args ()
  ;; SBCL は処理した起動のオプションを *posix-argv* から除くので、残りはプログラム名と引数だけ
  (let ((tail (member "--end-toplevel-options" sb-ext:*posix-argv* :test #'string=)))
    (if tail (cdr tail) (cdr sb-ext:*posix-argv*))))

(defun arg (key &optional default)
  "key=value の value を文字列で返す"
  (let* ((prefix (concatenate 'string key "="))
         (hit (find-if (lambda (a) (and (>= (length a) (length prefix))
                                        (string= prefix a :end2 (length prefix))))
                       (args))))
    (if hit (subseq hit (length prefix)) default)))

(defun arg-read (key &optional default)
  "key=value の value を Lisp の値として読む(記号はキーワード)。例 source=(cpitch (cpint cpintfref))"
  (let ((s (arg key nil)))
    (if s
        (let ((*package* (find-package "KEYWORD"))
              (*read-eval* nil))
          (read-from-string s))
        default)))

(defun elapsed (start)
  (/ (- (get-internal-real-time) start) (float internal-time-units-per-second)))

(export '(args arg arg-read elapsed))
