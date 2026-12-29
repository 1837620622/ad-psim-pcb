Procedure ExportPcb;
Var
    Board : IPCB_Board;
    Iter : IPCB_BoardIterator;
    Comp : IPCB_Component;
    Track : IPCB_Track;
    Via : IPCB_Via;
    Stack : IPCB_LayerStack_V7;
    LayerObj : IPCB_LayerObject_V7;
    OutLines, Inputs : TStringList;
    PcbPath : String;
    Mm, ThickMils : Double;
    LayerCount, CopperUm, OriginXUm, OriginYUm : Integer;
Begin
    Mm := 1 / 393700.7874;
    Inputs := TStringList.Create;
    Inputs.LoadFromFile('__INPUTS__');
    PcbPath := Inputs.Strings(0);
    ResetParameters;
    Client.OpenDocument('PCB', PcbPath);
    Board := PCBServer.GetCurrentPCBBoard;
    OutLines := TStringList.Create;
    If Board = Nil Then
    Begin
        OutLines.Add('Failed=Could not open PCB board: ' + PcbPath);
        OutLines.SaveToFile('__STATUS__');
        OutLines.Free;
        Inputs.Free;
        Exit;
    End;
    OutLines.Add('META|PCB|' + Board.FileName);
    LayerCount := 0;
    CopperUm := 0;
    Try
        Stack := Board.LayerStack_V7;
        If Stack <> Nil Then
        Begin
            LayerObj := Stack.FirstLayer;
            While LayerObj <> Nil Do
            Begin
                ThickMils := 0;
                Try
                    ThickMils := LayerObj.CopperThickness / 10000.0;
                Except
                    ThickMils := 0;
                End;
                If ThickMils > 0 Then
                Begin
                    LayerCount := LayerCount + 1;
                    If LayerObj.LayerID = eTopLayer Then
                        CopperUm := Round(ThickMils * 25.4)
                    Else If CopperUm = 0 Then
                        CopperUm := Round(ThickMils * 25.4);
                End;
                LayerObj := Stack.NextLayer(LayerObj);
            End;
        End;
    Except
        LayerCount := 0;
    End;
    If LayerCount <= 0 Then LayerCount := 4;
    OriginXUm := Round(Board.BoardOutline.BoundingRectangle.Left * Mm * 1000);
    OriginYUm := Round(Board.BoardOutline.BoundingRectangle.Bottom * Mm * 1000);
    OutLines.Add(
        'BOARD|' +
        FloatToStr((Board.BoardOutline.BoundingRectangle.Right - Board.BoardOutline.BoundingRectangle.Left) * Mm) + '|' +
        FloatToStr((Board.BoardOutline.BoundingRectangle.Top - Board.BoardOutline.BoundingRectangle.Bottom) * Mm) + '|' +
        IntToStr(LayerCount)
    );
    If CopperUm > 0 Then OutLines.Add('COPPER|' + IntToStr(CopperUm));
    OutLines.Add('ORIGIN|' + IntToStr(OriginXUm) + '|' + IntToStr(OriginYUm));
    Iter := Board.BoardIterator_Create;
    Iter.AddFilter_ObjectSet(MkSet(eComponentObject));
    Iter.AddFilter_LayerSet(AllLayers);
    Comp := Iter.FirstPCBObject;
    While Comp <> Nil Do
    Begin
        OutLines.Add(
            'COMP|' + Comp.Name.Text + '|' + Comp.Pattern + '|' + Layer2String(Comp.Layer) + '|' +
            FloatToStr(Comp.x * Mm) + '|' + FloatToStr(Comp.y * Mm) + '|' + FloatToStr(Comp.Rotation)
        );
        Comp := Iter.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iter);

    Iter := Board.BoardIterator_Create;
    Iter.AddFilter_ObjectSet(MkSet(eTrackObject));
    Iter.AddFilter_LayerSet(SignalLayers);
    Track := Iter.FirstPCBObject;
    While Track <> Nil Do
    Begin
        If Track.Net <> Nil Then
            OutLines.Add(
                'TRACK|' + Track.Net.Name + '|' + Layer2String(Track.Layer) + '|' +
                FloatToStr(Track.x1 * Mm) + '|' + FloatToStr(Track.y1 * Mm) + '|' +
                FloatToStr(Track.x2 * Mm) + '|' + FloatToStr(Track.y2 * Mm) + '|' +
                FloatToStr(Track.Width * Mm)
            );
        Track := Iter.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iter);

    Iter := Board.BoardIterator_Create;
    Iter.AddFilter_ObjectSet(MkSet(eViaObject));
    Iter.AddFilter_LayerSet(AllLayers);
    Via := Iter.FirstPCBObject;
    While Via <> Nil Do
    Begin
        If Via.Net <> Nil Then
            OutLines.Add(
                'VIA|' + Via.Net.Name + '|' + FloatToStr(Via.x * Mm) + '|' + FloatToStr(Via.y * Mm) + '|' +
                FloatToStr(Via.HoleSize * Mm) + '|' + FloatToStr(Via.Size * Mm)
            );
        Via := Iter.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(Iter);

    OutLines.SaveToFile('__DUMP__');
    OutLines.Clear;
    OutLines.Add('Complete');
    OutLines.SaveToFile('__STATUS__');
    OutLines.Free;
    Inputs.Free;
End;
