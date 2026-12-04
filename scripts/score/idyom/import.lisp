;;;; 曲を取り込む(T47)
;;;;   sbcl ... --load init.lisp --load import.lisp --end-toplevel-options \
;;;;     type=krn path=<フォルダ/> id=1 description="BCMCL soprano" [spines=all]
;;;; type: krn(Humdrum kern)・mid(MIDI)・lisp(IDyOM の :lisp の形の 1 ファイル)
;;;; path: krn・mid はフォルダ(末尾の / が要る。中の *.krn / *.mid をすべて)か 1 ファイル
;;;; spines: kern の何本目のスパインを取り込むか。既定は (1)(1 本目だけ。IDyOM の既定)。all ですべて(和声に要る)
;;;; 同じ id がすでにあれば消してから取り込む。学習したモデルのキャッシュは消さない(init-db.lisp か analyse.lisp の既定)

(in-package #:idyom-run)

(let* ((type (arg-read "type"))
       (path (arg "path"))
       (id (arg-read "id"))
       (description (arg "description" (format nil "~A" path)))
       (spines (arg "spines" "(1)"))
       (start (get-internal-real-time)))
  (unless (and type path id)
    (message "使い方: type=krn|mid|lisp path=<パス> id=<番号> [description=..] [spines=all|(1 4)]")
    (sb-ext:exit :code 2))
  (connect)
  (when (eq type :krn)
    (setf kern2db::*spines*
          (if (string-equal spines "all") nil (arg-read "spines"))))
  (when (idyom-db:get-dataset id)
    (let ((*standard-output* (make-broadcast-stream)))
      (idyom-db:delete-dataset id)))
  (let ((*standard-output* (make-broadcast-stream)))
    (idyom-db:import-data type path description id))
  (let ((ncomp (md:count-compositions id))
        (nev (car (clsql:query (format nil "SELECT count(*) FROM mtp_event WHERE dataset_id = ~A;" id)
                               :flatp t))))
    (message "取り込んだ: データセット ~A(~A)曲 ~A、音 ~A、~,1F 秒" id description ncomp nev (elapsed start))
    (format t "dataset~Cid~C~A~Ccompositions~C~A~Cevents~C~A~Cseconds~C~,2F~%"
            #\Tab #\Tab id #\Tab #\Tab ncomp #\Tab #\Tab nev #\Tab #\Tab (elapsed start))))
