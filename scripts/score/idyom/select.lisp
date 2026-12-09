;;;; IDyOM の観点の自動選択(T49)
;;;;   run.sh select id=1 target=(cpitch) basis=(cpitch cpint contour cpintfref) models=both+ k=10
;;;;          [max-links=2] [min-links=2] [method=hill-climber|best-first] [dp=nil]
;;;; IDyOM 1.8 の viewpoint-selection:dataset-viewpoint-selection をそのまま呼ぶ(idyom:idyom の source=:select と同じ中身)。
;;;; 候補は basis の観点と、その max-links 個までの連結(idyom::generate-viewpoint-systems)。前向き・後ろ向きの山登りで、
;;;; 交差検証の平均の IC(曲ごとの平均の平均)が最も小さい組を探す。
;;;; 交差検証の分け方は data/resampling/<id>-<k>.resample(.gz)があればそれを使う(組を守る分割を自分で書ける。T49)。
;;;; 注意: IDyOM 1.8 の選択は texture・voices を解析に渡さない(単旋律でだけ使う)。学習したモデルは data/models に残る(番号で引かれる)。
;;;; 標準出力の最後に selected<TAB>source<TAB><選んだ観点><TAB>mean_ic<TAB><値>

(in-package #:idyom-run)

(let* ((id (arg-read "id"))
       (target (arg-read "target" '(:cpitch)))
       (basis (arg-read "basis" '(:cpitch :cpint :contour :cpintfref)))
       (models (arg-read "models" :both+))
       (k (arg-read "k" 10))
       (max-links (arg-read "max-links" 2))
       (min-links (arg-read "min-links" 2))
       (method (arg-read "method" :hill-climber))
       (dp (arg-read "dp" nil))
       (start (get-internal-real-time)))
  (unless id
    (message "使い方: id=<番号> [target=(cpitch)] [basis=(...)] [models=both+] [k=10] [max-links=2]")
    (sb-ext:exit :code 2))
  (connect)
  (let* ((candidates (idyom::generate-viewpoint-systems basis max-links min-links '(:any) nil))
         (selected nil))
    (message "観点の選択: データセット ~A、候補 ~A 個 ~(~A~)" id (length candidates) candidates)
    (setf selected (viewpoint-selection:dataset-viewpoint-selection
                    id target candidates
                    :k k :models models :max-links max-links :dp dp :method method))
    (let ((ic (resampling:output-information
               (resampling:idyom-resample id target selected :k k :models models) 1)))
      (message "選んだ観点 ~(~A~)、平均の IC ~,4F bit、~,1F 秒" selected ic (elapsed start))
      (format t "~&selected~Csource~C~(~S~)~Cmean_ic~C~,4F~Cseconds~C~,1F~%"
              #\Tab #\Tab selected #\Tab #\Tab ic #\Tab #\Tab (elapsed start)))))
