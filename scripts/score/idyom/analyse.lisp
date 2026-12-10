;;;; IDyOM で解析し、出来事ごとの表を書く(T47)
;;;;   run.sh analyse id=1 target=(cpitch) source=(cpitch) models=both+ k=10 out=<フォルダ>
;;;;          [texture=melody|harmony] [voices=(1 2 3 4)] [pretraining=(2)] [ltm-cache=nil] [fold-cache=t]
;;;;          [stm-order=nil] [ltm-order=nil] [format=dat|compact]
;;;; models: stm・ltm・ltm+・both・both+。ltm・both は曲集を k 分割の交差検証で学習する(k=:full は 1 曲抜き)。
;;;;   pretraining で別のデータセットを LTM の学習に足す(k=1 なら学習はそれだけ。1 曲の解析に使う)
;;;; 出力: out のフォルダに IDyOM が名前を付けた .dat(空白区切り、1 行 1 出来事)。
;;;;   標準出力の最後の行に、出来事の平均の IC・エントロピーと曲ごとの平均の平均、かかった秒数
;;;; ltm-cache: 学習したモデルを *idyom-root* の data/models に残して使い回すか(データセットの番号で引くので既定は使わない)
;;;; fold-cache: 交差検証の分け方を data/resampling に残すか(既定は残す。残した分け方は番号ごとに使い回される)
;;;;   自分で書いた分け方(music_io/idyom.py の write_resampling。T49 の組を守る分割)を使うときも t
;;;; format: dat は IDyOM の .dat(予測の分布の列を含む。h-cpitch の STM・全 123 曲で 370MB・書くのに 4〜5 分)。
;;;;   compact は予測する観点が 1 つのときだけ使え、出来事ごとに melody.id note.id probability ic entropy だけを空白区切りで書く
;;;;   (拡張子 .tsv、同じ場合 377KB・書くのに約 2 秒。値は .dat と 1e-6 bit 以内で一致。music_io.idyom.read_output はどちらも読める。T48・T58)。
;;;;   既定は、予測する観点が 1 つなら compact、複数なら dat(T58。以前の既定は dat。.dat が要るときは format=dat)。
;;;;   IDyOM の出力の関数(format-information-content)には列を絞る引数がない(detail は 1: 未実装、2: 曲ごとの平均だけ、3: 全列)ので、
;;;;   予測(prediction-sets)から要る列だけを自分で求める
;;;;
;;;; idyom:idyom をそのまま使わず、中の 2 段(resampling:idyom-resample と format-information-content)を呼ぶ。
;;;; idyom:idyom は最後に予測を表(dataframe)に直して平均を出すが、和声(h-cpitch。予測の分布が数千の列)では
;;;; それが計算の本体より長くかかるため、平均は書いた .dat から求める。観点の自動選択(source=select)は T49 で足す

(in-package #:idyom-run)

(defun write-compact (predictions path)
  "予測する観点が 1 つの予測(resampling:idyom-resample の戻り値)を、出来事ごとの確率・IC・エントロピーの表にする。
   予測の分布から自分で求める(IDyOM の表への変換を通さないので、和声でも速い)"
  (let ((rows '()))
    (dolist (cv-set predictions)            ; 交差検証の分割ごと
      (dolist (feature-set cv-set)          ; 予測する観点ごと(1 つだけ)
        (dolist (sp (prediction-sets:prediction-set feature-set))   ; 曲ごと
          (let ((cid (prediction-sets:prediction-index sp)))
            (dolist (ep (prediction-sets:prediction-set sp))         ; 出来事ごと
              (let* ((event (prediction-sets:prediction-event ep))
                     (eid (md:get-event-index (md:get-identifier event)))
                     (p (float (cadr (prediction-sets:event-prediction ep)) 1d0))
                     (h (float (prediction-sets:shannon-entropy (prediction-sets:prediction-set ep)) 1d0)))
                (push (list (1+ cid) (1+ eid) p (- (log p 2d0)) h) rows)))))))
    (setf rows (sort rows (lambda (a b) (or (< (first a) (first b))
                                            (and (= (first a) (first b)) (< (second a) (second b)))))))
    (with-open-file (o path :direction :output :if-exists :supersede)
      (format o "melody.id note.id probability ic entropy~%")
      (dolist (r rows)
        (format o "~D ~D ~,8F ~,8F ~,8F~%" (first r) (second r) (third r) (fourth r) (fifth r))))
    (length rows)))

(defun split-spaces (line)
  (let ((out '()) (start nil))
    (dotimes (i (length line))
      (if (char= (char line i) #\Space)
          (when start (push (subseq line start i) out) (setf start nil))
          (unless start (setf start i))))
    (when start (push (subseq line start) out))
    (nreverse out)))

(defun dat-means (path)
  "IDyOM の .dat から (出来事の平均の IC, 平均のエントロピー, 曲ごとの平均 IC の平均, 出来事の数)"
  (with-open-file (s path)
    (let* ((head (split-spaces (read-line s)))
           (ic (position "ic" head :test #'string=))
           (en (position "entropy" head :test #'string=))
           (mid (position "melody.id" head :test #'string=))
           (n 0) (sic 0d0) (sen 0d0) (per (make-hash-table :test #'equal)))
      (loop for line = (read-line s nil) while line
            do (let* ((f (split-spaces line))
                      (x (let ((*read-default-float-format* 'double-float))
                           (read-from-string (nth ic f))))
                      (y (let ((*read-default-float-format* 'double-float))
                           (read-from-string (nth en f)))))
                 (incf n) (incf sic x) (incf sen y)
                 (push x (gethash (nth mid f) per))))
      (let ((comp '()))
        (maphash (lambda (k v) (declare (ignore k)) (push (/ (reduce #'+ v) (length v)) comp)) per)
        (values (/ sic n) (/ sen n) (/ (reduce #'+ comp) (length comp)) n)))))

(let* ((id (arg-read "id"))
       (target (arg-read "target" '(:cpitch)))
       (source (arg-read "source" '(:cpitch)))
       (models (arg-read "models" :both+))
       (k (arg-read "k" 10))
       (texture (arg-read "texture" :melody))
       (voices (arg-read "voices"))
       (pretraining (arg-read "pretraining"))
       (out (arg "out"))
       (ltm-cache (arg-read "ltm-cache" nil))
       (fold-cache (arg-read "fold-cache" t))
       (ltmo (apply #'resampling::check-model-defaults
                    (cons mvs::*ltm-params* (list :order-bound (arg-read "ltm-order" nil)))))
       (stmo (apply #'resampling::check-model-defaults
                    (cons mvs::*stm-params* (list :order-bound (arg-read "stm-order" nil)))))
       (fmt (arg-read "format" (if (= (length target) 1) :compact :dat)))
       (start (get-internal-real-time)))
  (when (and (eq fmt :compact) (/= (length target) 1))
    (message "format=compact は予測する観点が 1 つのときだけ")
    (sb-ext:exit :code 2))
  (unless (and id out (listp source))
    (message "使い方: id=<番号> out=<フォルダ> [target=(cpitch)] [source=(cpitch)] [models=both+] [k=10] ...")
    (sb-ext:exit :code 2))
  (connect)
  (let* ((filename (apps:dataset-modelling-filename id target source :extension (if (eq fmt :compact) ".tsv" ".dat") :detail 3
                                                    :pretraining-ids pretraining :k k
                                                    :texture texture :voices voices
                                                    :models models :ltmo ltmo :stmo stmo))
         (filepath (ensure-directories-exist (merge-pathnames filename (utils:ensure-directory out))))
         (predictions (resampling:idyom-resample id target source
                                                 :pretraining-ids pretraining :k k
                                                 :models models :ltmo ltmo :stmo stmo
                                                 :voices voices :texture texture
                                                 :use-resampling-set-cache? fold-cache
                                                 :use-ltms-cache? ltm-cache))
         (t-model (elapsed start)))
    (if (eq fmt :compact)
        (write-compact predictions filepath)
        (resampling:format-information-content predictions filepath id 3))
    (multiple-value-bind (ic entropy comp-ic n) (dat-means filepath)
      (message "解析した: データセット ~A ~(~A~) ~(~A~) ~(~A~) ~(~A~)、出来事 ~A、平均の IC ~,3F・エントロピー ~,3F bit(曲ごとの平均 ~,3F)、予測 ~,1F 秒・全体 ~,1F 秒~%  ~A"
               id texture target source models n ic entropy comp-ic t-model (elapsed start) filepath)
      (format t "~&result~Cid~C~A~Cmodels~C~(~A~)~Cevents~C~A~Cmean_ic~C~,4F~Cmean_entropy~C~,4F~Ccomposition_mean_ic~C~,4F~Cpredict_seconds~C~,2F~Cseconds~C~,2F~%"
              #\Tab #\Tab id #\Tab #\Tab models #\Tab #\Tab n #\Tab #\Tab ic #\Tab #\Tab entropy
              #\Tab #\Tab comp-ic #\Tab #\Tab t-model #\Tab #\Tab (elapsed start))
      (format t "~&output~Cpath~C~A~%" #\Tab #\Tab (namestring filepath)))))
