;;;; 観点の系 1 つの交差検証の評価(T58。観点の選択を並べて動かすための部品)
;;;;   run.sh evaluate id=1 target=(cpitch) source=((cpint ioi) cpitch) models=both+ k=10 [ltm-cache=nil]
;;;;   run.sh evaluate mode=candidates basis=(cpitch cpint contour cpintfref) [max-links=2] [min-links=2]
;;;; select.lisp が呼ぶ viewpoint-selection:dataset-viewpoint-selection の中の評価(verify-viewpoint-system と resampling:idyom-resample、
;;;; resampling:output-information)を、1 つの系について 1 回の起動で行う。選択の探索(山登り)は呼び出す側(music_io/idyom_select.py)が持つ。
;;;; データベースは読むだけ(書き込みは取り込みだけ)なので、同時に何本動かしてもよい。交差検証の分け方のファイルは先に作っておく
;;;; (なければ idyom-resample が書くので、同時に動かすと競合する)。ltm-cache は既定で使わない(学習したモデルを data/models に書かない)。
;;;; 標準出力: evaluated<TAB>source<TAB><系><TAB>mean_ic<TAB><値 か nil(予測する観点を含まない系)><TAB>seconds<TAB><秒>
;;;; mode=candidates は select.lisp と同じ候補の観点の組を candidate<TAB>source<TAB><系> の行で出す(評価はしない)

(in-package #:idyom-run)

(let* ((mode (arg-read "mode" :evaluate))
       (id (arg-read "id"))
       (target (arg-read "target" '(:cpitch)))
       (start (get-internal-real-time))
       (*print-pretty* nil))
  (ecase mode
    (:candidates
     (let* ((basis (arg-read "basis" '(:cpitch :cpint :contour :cpintfref)))
            (candidates (let ((*standard-output* *error-output*))
                          (idyom::generate-viewpoint-systems basis (arg-read "max-links" 2) (arg-read "min-links" 2)
                                                             '(:any) nil))))
       (dolist (c candidates)
         (format t "~&candidate~Csource~C~(~S~)~%" #\Tab #\Tab c))))
    (:evaluate
     (let ((source (arg-read "source"))
           (models (arg-read "models" :both+))
           (k (arg-read "k" 10)))
       (unless (and id source (listp source))
         (message "使い方: id=<番号> source=(...) [target=(cpitch)] [models=both+] [k=10]")
         (sb-ext:exit :code 2))
       (connect)
       (let ((ic (when (viewpoint-selection::verify-viewpoint-system target source)
                   (let ((*standard-output* *error-output*))
                     (resampling:output-information
                      (resampling:idyom-resample id target source :k k :models models
                                                                  :use-ltms-cache? (arg-read "ltm-cache" nil))
                      1)))))
         (format t "~&evaluated~Csource~C~(~S~)~Cmean_ic~C~A~Cseconds~C~,2F~%"
                 #\Tab #\Tab source #\Tab #\Tab
                 (if ic (let ((*read-default-float-format* 'double-float)) (format nil "~S" (float ic 1d0))) "nil")
                 #\Tab #\Tab (elapsed start)))))))
