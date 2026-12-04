;;;; データベースを作り直す(T47)。表を消して作り直すので、取り込んだ曲はすべて消える
;;;;   IDYOM_DB=output/idyom/idyom.sqlite sbcl --noinform --non-interactive --no-userinit \
;;;;     --load scripts/score/idyom/init.lisp --load scripts/score/idyom/init-db.lisp
;;;; 学習したモデルと分割のキャッシュ(*idyom-root* の data/cache・data/models・data/resampling)は
;;;; データセットの番号で引かれるので、同じ番号で取り込み直す前に消す(このスクリプトが消す)

(in-package #:idyom-run)

(connect :if-exists :old)
(idyom-db:initialise-database)
(dolist (sub '("data/cache/" "data/models/" "data/resampling/"))
  (let ((dir (merge-pathnames sub cl-user::*idyom-root*)))
    (when (probe-file dir)
      (sb-ext:delete-directory dir :recursive t)
      (ensure-directories-exist dir))))
(message "データベースを初期化した: ~A" cl-user::*idyom-db-file*)
