;;;; 取り込んだ曲の出来事を表にして出す(T47。取り込みの確かめ用)
;;;;   run.sh events id=1 [texture=melody|harmony] [composition=0] [voices=(1 4)]
;;;;          [viewpoints=(onset dur bioi deltast cpitch phrase keysig mode barlength)] [out=<TSV>]
;;;; composition を省くと全曲の出来事の数だけを出す(曲の番号・名前・出来事の数)。
;;;; composition を付けると、その曲の出来事ごとに観点の値を出す(和声では h-cpitch なども)

(in-package #:idyom-run)

(let* ((id (arg-read "id"))
       (texture (arg-read "texture" :melody))
       (composition (arg-read "composition"))
       (voices (arg-read "voices"))
       (vps (arg-read "viewpoints" '(:onset :dur :bioi :deltast :cpitch :phrase :keysig :mode :barlength)))
       (out (arg "out")))
  (connect)
  (let ((stream (if out (open out :direction :output :if-exists :supersede) *standard-output*)))
    (unwind-protect
         (if (null composition)
             (let ((seqs (md:get-music-objects id nil :texture texture :voices voices)))
               (format stream "composition~Cdescription~Cevents~%" #\Tab #\Tab)
               (loop for s in seqs for i from 0
                     do (format stream "~A~C~A~C~A~%" i #\Tab (md:description s) #\Tab (length s))))
             (let* ((seq (md:get-music-objects id composition :texture texture :voices voices))
                    (events (coerce seq 'list))
                    (viewpoints (mapcar #'viewpoints:get-viewpoint vps)))
               (format stream "~{~(~A~)~^	~}~%" (cons :event vps))
               (loop for i from 1 to (length events)
                     do (format stream "~A~{	~A~}~%" (1- i)
                                (mapcar (lambda (v)
                                          (let ((x (viewpoints:viewpoint-element v (subseq events 0 i))))
                                            (if (viewpoints:undefined-p x) "NA" x)))
                                        viewpoints)))))
      (when out (close stream)))))
